#!/usr/bin/env python3
"""Boot a real OpenWrt x86-64 image in QEMU and test the 9router-go opkg package
inside it, end to end.

Why a VM and not a chroot: only a booted kernel runs procd as PID 1, so this is
the only way to prove `/etc/init.d/9router-go start` actually brings the gateway
up and answers /health. A chroot or docker rootfs can run `opkg install` but not
the service, which is the part that has failed in the past.

How the test file gets in: QEMU's user-mode network (slirp) lets the guest reach
the host at 10.0.2.2. We serve the built .ipk files from a local HTTP server on
the host; slirp delivers 10.0.2.2:<port> to the host's loopback, so the guest's
`wget` pulls the package with no ssh keys or shared folders.

Usage:
  scripts/python openwrt-vm-test.py --image openwrt.img --ipk-dir dist/ipk/x86_64 \
      --version 1.9.18-exp.6 --port 20130

`scripts/python` is the portable interpreter picker: on Windows `python3`
and `python` on PATH may be the Microsoft Store stub, which exits
non-zero without running anything. See scripts/python for the full reason.

Exit 0 when every assertion passes; non-zero on the first failure, with the
captured serial output so the CI log shows where it broke.
"""
import argparse
import http.server
import io
import os
import re
import shutil
import socket
import subprocess
import sys
import tarfile
import tempfile
import threading
import time

# QEMU is the only external binary required. Prefer a KVM-accelerated machine
# (GitHub runners expose /dev/kvm, so boot is ~30s not ~5min); fall back to TCG.
def qemu_binary():
    """The QEMU binary, resolved at call time.

    This check used to run at import, so importing the module without QEMU on
    PATH exited the interpreter: the Serial/command/command_retry assertions
    could not be unit tested anywhere QEMU is not installed. main() calls this
    once and fails with the same message.
    """
    path = shutil.which("qemu-system-x86_64")
    if path is None:
        raise RuntimeError("qemu-system-x86_64 not found; install qemu-system-x86")
    return path

SERIAL_TIMEOUT = 240  # seconds to wait for the login prompt after boot
CMD_TIMEOUT = 90      # seconds per in-guest command


def last_line(out):
    """The last line of a command's output, or '' when there was none.

    `splitlines()[-1]` raises IndexError on an empty result, and the guard on
    most of these reads is `ok` — a prompt byte was seen, not that anything
    printed. A dead console or a trimmed log slice then ends the run in a
    traceback that skips the summary, losing which check failed after twenty
    minutes of boot.
    """
    lines = out.strip().splitlines()
    return lines[-1] if lines else ""


def have_kvm():
    return os.path.exists("/dev/kvm")


class Serial:
    """Drive the QEMU serial console.

    A reader thread continuously drains stdout into `buf` under a lock, so the
    main thread can poll for a pattern against a deadline without ever blocking
    forever on a quiet guest (which is what a direct `read(1)` would do if QEMU
    hangs). Each `wait` consumes the matched pattern out of `buf`, so the next
    wait starts from a clean buffer and cannot match a stale prompt left by the
    previous command."""

    def __init__(self, proc):
        self.proc = proc
        self.buf = b""
        self.lock = threading.Lock()
        self.log = []
        self.logdropped = 0
        self.loglock = threading.Lock()
        self.alive = True
        self._seq = 0
        self.reader = threading.Thread(target=self._read, daemon=True)
        self.reader.start()

    def _read(self):
        try:
            # Raw os.read on the fd, not a buffered read: on Linux a pipe
            # returns data as it arrives, but on Windows a buffered read(4096)
            # blocks until the whole buffer is full, so the console would
            # appear to hang. os.read returns whatever is available now.
            while True:
                chunk = os.read(self.proc.stdout.fileno(), 4096)
                if not chunk:
                    break
                with self.lock:
                    self.buf += chunk
                with self.loglock:
                    self.log.append(chunk)
                    if len(self.log) > 4000:
                        self.logdropped += len(self.log) - 2000
                        self.log = self.log[-2000:]
        except Exception:
            pass
        finally:
            self.alive = False

    def _wait_for(self, pattern, timeout):
        pat = pattern if isinstance(pattern, bytes) else pattern.encode()
        deadline = time.time() + timeout
        while time.time() < deadline:
            with self.lock:
                idx = self.buf.find(pat)
                if idx != -1:
                    # Consume up to and including the match so the next wait
                    # starts clean and cannot match a stale prompt.
                    self.buf = self.buf[idx + len(pat):]
                    return True
            if not self.alive:
                # stdout reached EOF, so QEMU has exited: the pattern can never
                # arrive. Return at once instead of burning the whole timeout,
                # which is what made a dead QEMU look like a slow boot.
                return False
            time.sleep(0.05)
        return False

    def wait_any(self, patterns, timeout):
        """Wait for the first of several patterns; return the one that matched.

        Used for the boot handshake, where the guest either prints the
        `askfirst` banner (and then needs a keypress before a login prompt) or
        goes straight to the prompt. Consumes through the match, like
        `_wait_for`, so the buffer cannot hand the same text to a later wait.
        """
        pats = [p if isinstance(p, bytes) else p.encode() for p in patterns]
        deadline = time.time() + timeout
        while time.time() < deadline:
            with self.lock:
                best = None
                for pat in pats:
                    idx = self.buf.find(pat)
                    if idx != -1 and (best is None or idx < best[0]):
                        best = (idx, pat)
                if best is not None:
                    idx, pat = best
                    self.buf = self.buf[idx + len(pat):]
                    return pat
            if not self.alive:
                return None
            time.sleep(0.05)
        return None
    def send(self, line):
        self.proc.stdin.write(line.encode() + b"\r")
        self.proc.stdin.flush()
    def send_key(self, ch="\r"):
        """Send a bare keypress.

        QEMU's `-nographic` serial is a raw terminal, so Enter arrives as CR.
        busybox `askfirst` blocks on exactly this keypress before it opens the
        console.
        """
        self.proc.stdin.write(ch.encode())
        self.proc.stdin.flush()

    def wait(self, pattern, timeout=CMD_TIMEOUT):
        return self._wait_for(pattern, timeout)

    def command(self, cmd, expect, timeout=CMD_TIMEOUT):
        """Run `cmd` in the guest and wait for it to finish. Returns (matched,
        output) where output is what the guest printed after the command was
        sent, for assertions."""
        # A prompt left in the buffer would satisfy `expect` before this command
        # has printed a byte, so the caller would assert on an empty result
        # while the real output arrived later — a command that plainly
        # succeeded in the serial log was reported as a failure with no output.
        # Clear the buffer, then end the command with a token whose echo cannot
        # be confused with its output: the console echoes `echo "MR""K1"` while
        # the shell prints `MRK1`, so only a finished command produces it.
        with self.lock:
            self.buf = b""
        with self.loglock:
            start = self.logdropped + len(self.log)
        self._seq += 1
        token = f"MRK{self._seq}"
        self.send(f'{cmd}; echo "{token[:2]}""{token[2:]}"')
        finished = self.wait(token, timeout)
        ok = self.wait(expect, timeout) if finished else False
        with self.loglock:
            # `log` is trimmed in _read, so an index taken before the trim would
            # point past the end of the list. `logdropped` counts what was cut
            # so `start` stays meaningful.
            offset = max(0, start - self.logdropped)
            out = b"".join(self.log[offset:])
        # The command's own marker is scaffolding, not output: drop both the
        # console echo (`echo "MR""K1"`) and the value the shell printed.
        text = out.decode(errors="replace")
        text = text.replace(f'echo "{token[:2]}""{token[2:]}"', "").replace(token, "")
        # The raw stream ends with the next shell prompt (root@host:~# ). Drop
        # it so assertions on the last line see the command's real output, not
        # the prompt that follows it.
        text = re.sub(r"\S+@\S+:[^#]*#\s*$", "", text)
        return ok, text

    def command_retry(self, cmd, want, tries, timeout=CMD_TIMEOUT):
        """Run `cmd` up to `tries` times until `want` is found in the output,
        for checks that race a service coming up (the gateway needs a few
        seconds to bind its port after opkg install). `want` is a substring or
        a compiled regex. Returns the last (matched, output)."""
        ok, text = False, ""
        for _ in range(tries):
            ok, text = self.command(cmd, "#", timeout)
            if re.search(want, text):
                return True, text
            time.sleep(2)
        return False, text

    def dump(self):
        with self.loglock:
            return b"".join(self.log).decode(errors="replace")


def serve_dir(directory, port):
    """Serve `directory` over HTTP on the host loopback. slirp maps the guest's
    10.0.2.2:<port> here, so the guest can wget the packages.

    Returns the bound server, and the port actually bound is its
    `server_address[1]`: a retry binds a different one.

    free_port() reads an ephemeral port and closes its socket, so nothing
    reserves the port between the read and the bind below. On a busy host
    another process takes that window and the bind raises OSError - after the
    suite has already printed its "serving ... on 127.0.0.1:<port>" line and
    before the first check, with nothing torn down. SO_REUSEADDR does not help
    against a port another process holds, so the bind is retried on a fresh
    port (0 = the kernel chooses) instead of aborting the run.
    """
    handler = lambda *a, **k: http.server.SimpleHTTPRequestHandler(
        *a, directory=directory, **k)
    while True:
        try:
            httpd = http.server.ThreadingHTTPServer(("127.0.0.1", port), handler)
        except OSError:
            if port == 0:
                raise
            port = 0
            continue
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        return httpd


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def repo_root():
    """The repository root, from this file's own path (scripts/openwrt-vm-test.py)."""
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def upgrade_version(version):
    """The version of the second package: the same spelling with its last
    numeric component raised.

    opkg only unpacks a file whose version differs from the installed one
    ("is up to date" otherwise), and postinst replaces the runtime copy on any
    inequality, so the upgrade proof needs a version the first package did not
    already carry.
    """
    head, dot, tail = version.rpartition(".")
    if dot and tail.isdigit():
        return f"{head}.{int(tail) + 1}"
    return f"{version}.1"


def build_upgraded_ipk(ipk_path, version, work_dir):
    """Build the newer package with the repo's own builder; return its path.

    `make ipk` downloaded the release binary named by --version, and a bumped
    version has no release to download, so the binary is lifted out of the
    first package's data tarball — the same bytes the guest already runs — and
    tools/ipkbuild is called directly. `make ipk` itself cannot do this: the
    ipk target depends on ipk-bins, which downloads SHA256SUMS.txt for
    v$(VERSION), a 404 for a version no GitHub release carries.
    """
    binary = os.path.join(work_dir, "9router-go")
    os.makedirs(work_dir, exist_ok=True)
    with tarfile.open(ipk_path, "r:gz") as outer:
        payload_file = outer.extractfile("./data.tar.gz")
        if payload_file is None:
            raise RuntimeError(f"{ipk_path} carries no ./data.tar.gz")
        payload = payload_file.read()
    with tarfile.open(fileobj=io.BytesIO(payload), mode="r:gz") as data:
        member = data.extractfile("./usr/libexec/9router-go/9router-go")
        if member is None:
            raise RuntimeError(
                f"{ipk_path} carries no ./usr/libexec/9router-go/9router-go")
        with open(binary, "wb") as fh:
            shutil.copyfileobj(member, fh)
    os.chmod(binary, 0o755)

    pkg_dir = os.path.join(work_dir, "ipk")
    os.makedirs(pkg_dir, exist_ok=True)
    cmd = ["go", "run", "./tools/ipkbuild",
           "-out", pkg_dir, "-src", "openwrt", "-version", version,
           "-arch", f"x86_64={binary}"]
    proc = subprocess.run(cmd, cwd=repo_root(), capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError(f"ipkbuild failed for {version}: {proc.stderr}")
    return os.path.join(pkg_dir, "x86_64", f"9router-go_{version}_x86_64.ipk")


def wait_health(ser, port):
    """Poll /health until the gateway answers, the way an operator's first
    click would see it.

    The process is up before the listener is: Go's crypto/rand blocks until
    the kernel CSPRNG is seeded, which a guest with no entropy source only
    reaches minutes into boot. The loop's outcome is recorded, not just its
    duration: echoing OK=<n> on every path made the assertion textually true
    for a gateway that never answered - the one thing a 25-minute boot proves,
    passing silently. `ok=0` before the loop and `ok=1` on the break
    distinguish "answered after waiting" from "gave up".
    """
    return ser.command(
        "i=0; ok=0; while [ $i -lt 60 ]; do "
        "wget -qO- http://127.0.0.1:%s/health 2>/dev/null "
        "| grep -q '\"status\":\"ok\"' && { ok=1; break; }; "
        "i=$((i+1)); sleep 3; done; echo WAITED=$((i*3))s OK=$ok" % port,
        "#", 300)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--image", required=True)
    ap.add_argument("--ipk-dir", required=True, help="dir with the .ipk files")
    ap.add_argument("--version", required=True)
    ap.add_argument("--port", default="20130")
    ap.add_argument("--memory", default="1024")
    args = ap.parse_args()

    try:
        qemu = qemu_binary()
    except RuntimeError as err:
        sys.exit(str(err))

    ipk = os.path.join(args.ipk_dir, f"9router-go_{args.version}_x86_64.ipk")
    luci = os.path.join(args.ipk_dir, f"luci-app-9router-go_{args.version}_all.ipk")
    for f in (ipk, luci):
        if not os.path.exists(f):
            sys.exit(f"missing package: {f}")

    httpd = serve_dir(args.ipk_dir, free_port())
    # The port actually bound: a retry inside serve_dir binds a different one,
    # and the guest is told this one.
    http_port = httpd.server_address[1]
    print(f"serving {args.ipk_dir} on 127.0.0.1:{http_port}", flush=True)

    accel = "kvm" if have_kvm() else "tcg"
    print(f"booting OpenWrt (accel={accel})...", flush=True)
    def launch(accel):
        qargs = [
            qemu,
            "-m", args.memory,
            "-drive", f"file={args.image},format=raw,if=virtio",
            "-netdev", "user,id=net0",
            "-device", "e1000,netdev=net0",
            "-nographic",
            "-no-reboot",
            # Never write to the image file. The CI workflow caches these
            # images between runs, and a mutated image — package installed,
            # feed registered, overlay grown — makes the next run's fresh-boot
            # assertions meaningless. QEMU keeps the writes in a temporary
            # overlay for the life of this process, reboots included.
            "-snapshot",
            "-machine", f"accel={accel}",
            "-smp", "2",
            # A guest with no entropy source takes minutes to seed its CSPRNG,
            # and Go's crypto/rand blocks until it does: on 18.06 the kernel only
            # logged "crng init done" ~4½ minutes in, so the gateway was alive
            # but served nothing for that long. A virtio RNG seeds it at boot.
            # Not fatal if the image lacks the driver: the readiness poll below
            # still bounds the wait.
            "-device", "virtio-rng-pci",
        ]
        # stderr is teed to a file rather than a dropped PIPE: if QEMU dies or
        # produces no serial output the reason only exists there, and a PIPE
        # nobody reads can also deadlock QEMU once its stderr buffer fills.
        err_path = os.path.join(tmp, f"qemu-{accel}.stderr")
        err_fh = open(err_path, "wb")
        p = subprocess.Popen(qargs, stdin=subprocess.PIPE,
                             stdout=subprocess.PIPE, stderr=err_fh)
        return p, err_path, err_fh

    # Prefer KVM (fast on GitHub runners) but fall back to TCG. Under some
    # KVM configurations the guest produces no serial output at all and never
    # reaches a login prompt within SERIAL_TIMEOUT, while the same image boots
    # fine under TCG (verified locally: SeaBIOS -> GRUB -> login in ~17 s). If a
    # KVM boot yields no serial output after a short probe, relaunch under TCG
    # so the suite can actually run instead of failing on an unusable machine.
    # One directory per run: a fixed $TMPDIR/vm-9router-go is shared by
    # every concurrent run, so two runs overwrite each other's
    # diagnostic stderr file and the file a diagnosis reads can be the
    # other run's. The directory is removed once the summary is printed.
    tmp = tempfile.mkdtemp(prefix="vm-9router-go-")
    try:
        # The upgrade-proof package is built before the 25-minute boot: it is
        # pure host-side work, and a failure there (no Go on PATH, an .ipk the
        # builder cannot read) costs seconds now instead of a boot that cannot
        # prove the path. The lifecycle block below consumes it.
        next_version = upgrade_version(args.version)
        try:
            upgraded_ipk = build_upgraded_ipk(
                ipk, next_version, os.path.join(tmp, "upgrade"))
        except (OSError, tarfile.TarError, RuntimeError) as err:
            sys.exit(f"building the upgraded package failed: {err}")
        print(f"built the upgrade package {os.path.basename(upgraded_ipk)}",
              flush=True)

        def boot_and_wait(accel):
            p, err_path, err_fh = launch(accel)
            s = Serial(p)
            # The serial console is a busybox `askfirst` console: it prints
            # "Please press Enter to activate this console." and blocks until a key
            # arrives. Then these images drop straight to a root shell
            # (`root@OpenWrt:/#`) instead of prompting `login:`, so waiting for a
            # login prompt was why no image ever "booted" in this suite. Accept
            # either outcome: a login prompt (some images do ask) or the shell.
            at_login, at_shell = b"login:", b"root@"
            first = s.wait_any([b"Please press Enter", at_login, at_shell],
                               SERIAL_TIMEOUT)
            if first is not None and first.startswith(b"Please press Enter"):
                s.send_key()
                first = s.wait_any([at_login, at_shell], CMD_TIMEOUT)
            if first == at_login:
                s.send("root")
                first = s.wait_any([at_shell], CMD_TIMEOUT)
            return p, s, err_path, err_fh, first == at_shell

        proc, ser, qemu_err_path, qemu_err_fh, boot_ok = boot_and_wait(
            "kvm" if have_kvm() else "tcg")
        accel_note = ""
        if not boot_ok and have_kvm():
            # KVM is present but the guest produced no serial output. That is an
            # environment property, not a package failure, so retry under TCG and
            # let the suite run. The QEMU stderr captured by launch() is the only
            # record of why, so surface it.
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
            qemu_err_fh.close()
            sys.stderr.write(
                "[warn] no login prompt under accel=kvm, retrying with tcg\n"
                f"[warn] qemu stderr: {open(qemu_err_path).read()[-2000:]}\n")
            accel_note = " (kvm boot produced no login prompt; retried with tcg)"
            proc, ser, qemu_err_path, qemu_err_fh, boot_ok = boot_and_wait("tcg")
        boot_out = ser.dump()

        failures = []

        class BootFailure(Exception):
            """Raised by a fatal check to abort the boot/lifecycle sequence.

            A boot or login that never reached its prompt means none of the
            post-login assertions can run, so there is no point walking the rest of
            the sequence — but the failure still has to reach the summary. Raising
            here (instead of `return`-ing out of main) unwinds through the `finally`
            teardown and lands in the summary, which reports the failure and exits
            non-zero. Without this the job reported success while nothing was
            actually tested.
            """

        def check(name, ok, out, fatal=False):
            status = "PASS" if ok else "FAIL"
            print(f"[{status}] {name}", flush=True)
            if not ok:
                failures.append(name)
                print("---- output ----")
                print(out[-3000:])
                print("----------------", flush=True)
                if fatal:
                    raise BootFailure(name)

        try:
            # --- boot to a root shell ---
            # boot_and_wait already drove the console to a root shell (or a login
            # prompt it answered) and consumed that match, so there is nothing left
            # to wait for here — re-waiting was the double-wait bug that made this
            # always fail. Report the result the handshake captured.
            check("boot to root shell" + accel_note, boot_ok, boot_out, fatal=True)
            # Flush anything left from the boot banner so the first command's
            # wait('#') cannot match a stale prompt and return before it has run.
            with ser.lock:
                ser.buf = b""
            # A root shell appears ~6 s into boot, while procd has not finished
            # /etc/rc.d/S10boot: config_generate has not written /etc/config/network
            # yet, so `uci set network.lan...` answers "Entry not found" and every
            # edit below is silently dropped, leaving no br-lan and an unroutable
            # guest. Wait for the boot to actually finish before touching the
            # config, and treat a prompt that never gets there as a boot failure
            # rather than walking the rest of the sequence against a half-booted
            # system.
            ready = False
            deadline = time.time() + CMD_TIMEOUT
            while time.time() < deadline:
                _, probe_out = ser.command(
                    "uci -q get network.lan >/dev/null 2>&1 && "
                    "ip link show br-lan >/dev/null 2>&1; echo READY=$?", "#", 30)
                if "READY=0" in probe_out:
                    ready = True
                    break
                time.sleep(3)
            check("guest finishes boot initialization", ready, probe_out, fatal=True)

            # The combined image is 98 MB with ~80 MB free, while the package binary
            # is 50 MB and postinst keeps a second runtime copy of it under the data
            # dir. Both copies do not fit on the rootfs: `cp` fails with "No space
            # left on device", postinst falls back to the read-only package binary
            # and every later lifecycle assertion runs against a degraded install.
            # The data dir is the only tree that needs the room, so mount it on a
            # tmpfs sized for the copy; the install tree still goes to flash, which
            # is what the package has to prove.
            # A marker the command itself prints cannot fail: the guest's tty
            # echoes every byte sent to the serial console, and command() strips
            # only its own completion token out of the returned text, so
            # `"DATADIR_OK" in out` is satisfied by the echo of this very line and
            # a failed mount walks the rest of the suite into a degraded install.
            # Assert the chain's exit status, the way the INSTALL_RC and
            # NETCFG_RC checks below do.
            ok, out = ser.command(
                "mkdir -p /opt && mount -t tmpfs -o size=256M tmpfs /opt "
                "&& echo DATADIR_OK; echo DATADIR_RC=$?", "#")
            got = re.search(r"DATADIR_RC=(\d+)", out)
            check("guest has room for the runtime copy",
                  got is not None and got.group(1) == "0", out, fatal=True)

            # The stock image holds br-lan at 192.168.1.1/24, so the slirp network
            # the packages are served over (10.0.2.0/24, host gateway 10.0.2.2) is
            # unreachable. Adding the address ad-hoc is not enough: fw4 still binds
            # the lan zone to 192.168.1.0/24 and rejects the foreign source with
            # "Operation not permitted" (wget RC=4). Move the LAN interface onto the
            # slirp subnet through uci so the zone, the address and the default
            # route all agree.
            ok, out = ser.command(
                "uci set network.lan.ipaddr='10.0.2.15' && "
                "uci set network.lan.netmask='255.255.255.0' && "
                "uci set network.lan.gateway='10.0.2.2' && "
                "uci set network.lan.dns='10.0.2.3' && "
                "uci commit network; echo NETCFG_RC=$?; "
                "/etc/init.d/network restart >/dev/null 2>&1; "
                "sleep 5; echo NETDONE; ip -4 addr show br-lan", "#")
            # Split on the marker so the echoed command line cannot satisfy this,
            # and require the uci chain to have reported success: chaining the
            # edits with `;` previously let four failed `uci set` calls still pass
            # as long as the address happened to show up later.
            netcfg_rc = re.search(r"NETCFG_RC=(\d+)", out)
            check("guest moves its LAN onto the slirp network",
                  netcfg_rc is not None and netcfg_rc.group(1) == "0"
                  and "10.0.2.15" in out.split("NETDONE")[-1], out, fatal=True)

            # --- install the gateway package ---
            # Assert the transfer by byte size: a check that only looks for the
            # file name matches the echoed command line and passes on a truncated
            # or 404 body, which then fails later as a malformed package.
            gw_size = os.path.getsize(ipk)
            ok, out = ser.command(
                f"wget -O /tmp/gw.ipk http://10.0.2.2:{http_port}/"
                f"9router-go_{args.version}_x86_64.ipk >/dev/null 2>&1; "
                "echo SZ=$(wc -c </tmp/gw.ipk)", "#", 300)
            got = re.search(r"SZ=(\d+)", out)
            check("fetch gateway ipk over slirp",
                  got is not None and int(got.group(1)) == gw_size, out)

            # Extracting a 21 MB package on an emulated CPU is slow, and the marker
            # makes the result observable: a bare `opkg install` can return on a
            # stale prompt with no output, which then looks like a silent success.
            ok, out = ser.command("opkg install /tmp/gw.ipk 2>&1; "
                                  "echo INSTALL_RC=$?", "#", timeout=300)
            got = re.search(r"INSTALL_RC=(\d+)", out)
            check("opkg install 9router-go",
                  got is not None and got.group(1) == "0", out)

            # --- the service must actually run ---
            # procd's status line is the single word the init script prints; a bare
            # \d+ would match the "9router" in the echoed command and pass without
            # the service, and "is running" never matches what busybox prints.
            ok, out = ser.command_retry(
                "/etc/init.d/9router-go status", r"(?m)^\s*running\s*$", 8)
            check("init.d status reports running", ok, out)

            # The process is up before the listener is: Go's crypto/rand blocks until
            # the kernel CSPRNG is seeded, which a guest with no entropy source only
            # reaches minutes into boot (18.06 logged "crng init done" at 263 s).
            # Poll for the answer instead of spending a fixed handful of retries
            # on it, and report the wait when it never arrives — wait_health
            # records the outcome, not just the duration.
            ok, out = wait_health(ser, args.port)
            check("gateway answers /health",
                  ok and "OK=1" in out, out)

            # --- the dashboard answers where an operator's browser sits ---
            # Everything above polls loopback, and the bind host, the port and
            # the LAN firewall rule are each asserted in isolation elsewhere:
            # the three together - which is what reachability is - were never
            # proven. An init script that exports a hardcoded HOST=127.0.0.1
            # keeps every one of those checks green: the value binds, the port
            # answers on loopback, and the rule is still installed, while the
            # dashboard is unreachable from the LAN. The guest's br-lan was
            # moved onto the slirp subnet above, so 10.0.2.15 is the address
            # an operator on that network would use. The count is asserted
            # rather than a substring of the body: the console echoes the
            # command line, the echoed line carries the grep pattern itself,
            # and only grep -c's own number can fail.
            ok, out = ser.command(
                "wget -qO- http://10.0.2.15:%s/health 2>/dev/null "
                "| grep -c '\"status\":\"ok\"'" % args.port,
                "#")
            check("the dashboard answers on the guest's LAN address",
                  ok and last_line(out).strip() == "1", out)

            # --- UCI config was created by postinst ---
            ok, out = ser.command("uci get 9router-go.main.port", "#")
            check("uci config present",
                  ok and last_line(out).strip().isdigit(), out)

            # --- the helper scripts run without error ---
            ok, out = ser.command("9router-go-backup save >/dev/null 2>&1; echo rc=$?", "#")
            check("9router-go-backup save", ok and "rc=0" in out, out)

            # status reports the current registry, and nothing is registered yet —
            # the feed add below is what registers it. The documented answer to that
            # state is the "not registered" message plus rc=1, so asserting rc=0
            # tested an intent the tool never had.
            ok, out = ser.command("9router-go-feed status 2>&1; echo rc=$?", "#")
            check("9router-go-feed status reports the unregistered state",
                  ok and "not registered" in out and "rc=1" in out, out)

            # --- LuCI package installs and the Lua tree lands ---
            luci_size = os.path.getsize(luci)
            ok, out = ser.command(
                f"wget -O /tmp/luci.ipk http://10.0.2.2:{http_port}/"
                f"luci-app-9router-go_{args.version}_all.ipk >/dev/null 2>&1; "
                "echo SZ=$(wc -c </tmp/luci.ipk)", "#")
            got = re.search(r"SZ=(\d+)", out)
            check("fetch luci ipk",
                  got is not None and int(got.group(1)) == luci_size, out)

            ok, out = ser.command("opkg install /tmp/luci.ipk", "#")
            check("opkg install luci-app-9router-go",
                  ok and "Collected errors" not in out and "Configuring luci-app-9router-go" in out, out)

            ok, out = ser.command(
                "test -f /usr/lib/lua/luci/controller/9router-go.lua; echo rc=$?", "#")
            got = re.search(r"rc=(\d+)", out)
            # The echo trap that made the DATADIR_OK check above unfalsifiable:
            # `&& echo LUCI_OK` prints a marker this very command line already
            # contains, so the assertion passed with the Lua tree missing. The
            # exit status of `test` is the fact the check is about.
            check("luci controller installed",
                  got is not None and got.group(1) == "0", out)

            # --- the postinst logged the install ---
            ok, out = ser.command("logread | grep -c '9router-go: installed'", "#")
            check("postinst logged the install",
                  ok and last_line(out).strip() != "0", out)
            # --- the documented update path: feed add, opkg update, reinstall ---
            # Everything above installs from a file path, which bypasses the feed
            # entirely: the Packages index, the URL layout `9router-go-feed add`
            # builds, and opkg's own resolution are never exercised. The feed needs
            # the architecture directory under the served root, and /tmp/gw.ipk came
            # from the arch dir directly, so serve the parent on its own port.
            feed_root = os.path.dirname(os.path.abspath(args.ipk_dir))
            feed_httpd = serve_dir(feed_root, free_port())
            # The port actually bound: a retry inside serve_dir binds another.
            feed_port = feed_httpd.server_address[1]
            ok, out = ser.command(
                f"9router-go-feed add http://10.0.2.2:{feed_port}; echo rc=$?", "#")
            check("9router-go-feed add", ok and "rc=0" in out, out)
            # The verdict, not a window over it. `2>&1 | tail -5` let opkg's
            # fully-buffered stdout flush after the unbuffered stderr had already
            # gone down the pipe, which moved the whole error summary out of the
            # last five lines (measured on 18.06.9 and 23.05.5: opkg update exits 1
            # on the unsigned feed's .sig 404, and the piped text ends on the
            # stock telephony lines). Absence of an error string in a five-line
            # window is not a verdict, so the update runs observed instead: the
            # guest's own record that it read the served index — the Downloading
            # line for the feed port and opkg's list-cache line for it, both
            # spelled the same on the two releases this CI boots — and its exit
            # status. The drop itself is what opkg does with an unsigned feed by
            # decision, so the status is recorded, not asserted.
            ok, out = ser.command(
                "opkg update 2>&1; echo OPKGUPD_RC=$?", "#", 300)
            got = re.search(r"OPKGUPD_RC=(\d+)", out)
            check("opkg update reads the served feed",
                  ok and got is not None
                  and f"Downloading http://10.0.2.2:{feed_port}/" in out
                  and "Updated list of available packages in /var/opkg-lists/9router-go" in out,
                  out)
            # The generated secret must survive an upgrade: postinst only generates
            # one when the option is empty, and a reinstall that minted a new secret
            # would invalidate every dashboard session on the device.
            ok, out = ser.command("uci get 9router-go.main.jwt_secret", "#")
            secret_before = last_line(out).strip() if ok else ""
            ok, out = ser.command(
                "grep -c 9router-go-healthcheck /etc/crontabs/root", "#")
            cron_before = last_line(out).strip() if ok else "?"
            # opkg 2022 — 22.03 and later, 23.05.5 included — verifies
            # Packages.sig and discards a list that has none: measured on 23.05.5,
            # where the feed fetch returns 200 for Packages.gz, 404 for
            # Packages.sig, opkg logs "Signature file download failed. Remove wrong
            # Signature file.", /var/opkg-lists stays empty and `opkg install
            # <name>` answers "Unknown package". Setting `option check_signature 0`
            # does not change any of that on that image, measured the same way.
            # The feed is unsigned by decision, so record what this opkg does with
            # it rather than assert a working upgrade on every release.
            # The decisive test is remove-then-install-by-name: while the package is
            # installed opkg answers from its own record ("is up to date"), so a
            # feed that served nothing looks healthy.
            ser.command("opkg remove 9router-go 2>&1 | tail -2", "#", 300)
            ok, out = ser.command("opkg install 9router-go 2>&1", "#", 900)
            if "Configuring 9router-go" in out:
                # The served feed is the only place this install can have come
                # from: the package was removed two commands above, so `opkg
                # install 9router-go` resolves the name against the list `opkg
                # update` fetched from the URL `9router-go-feed add` wrote. Read
                # the guest's own record instead of passing `True` as the
                # condition, which no guest output could ever fail — an index
                # naming another build (a stale Filename, a Version from the
                # previous release, a Size that does not match the .ipk) printed
                # "Configuring 9router-go" just the same and still reported PASS,
                # so the documented update path was never actually proven.
                ok2, rec = ser.command(
                    "opkg list-installed 9router-go", "#", 120)
                check("opkg installs 9router-go from the feed",
                      ok and ok2 and "9router-go" in rec and args.version in rec,
                      out + "\n" + rec)
            else:
                check("this opkg drops the unsigned feed (no Packages.sig)",
                      ok and "Unknown package '9router-go'" in out, out)
                # postinst idempotency is still worth pinning: reinstall from the
                # file the suite fetched, which runs the same postinst a feed
                # download would have.
                ok, out = ser.command(
                    "opkg install /tmp/gw.ipk 2>&1 | tail -4", "#", 900)
                check("a reinstall from file still runs postinst",
                      ok and "Configuring 9router-go" in out, out)
                # The install by name is unreachable on both images CI boots
                # (measured on 18.06.9 and 23.05.5: an unsigned list is dropped
                # and `opkg install <name>` answers "Unknown package", with and
                # without `option check_signature 0`), so the served feed is
                # proved the way the guest can prove it — by reading back, over
                # the URL `9router-go-feed add` registered, the index opkg itself
                # fetched. Nothing else in CI reads the served feed: `go test`
                # compares the local Packages file with the local .ipk files, and
                # an index that names another build only shows up in front of a
                # router, as "the feed installs the wrong package". Both images
                # take this branch, so this is the assertion that actually runs.
                arch = os.path.basename(os.path.abspath(args.ipk_dir))
                ok, idx = ser.command(
                    f"wget -qO- http://10.0.2.2:{feed_port}/{arch}/Packages",
                    "#", 300)
                check("the served feed's index names this build",
                      ok and f"Filename: 9router-go_{args.version}_x86_64.ipk" in idx
                      and f"Version: {args.version}" in idx,
                      "install output: %r\nserved index: %r" % (out[:200], idx[-500:]))
            ok, out = ser.command(
                "grep -c 9router-go-healthcheck /etc/crontabs/root", "#")
            cron_after = last_line(out).strip() if ok else "?"
            check("a reinstall keeps exactly one probe cron line",
                  cron_after == "1" and cron_before == "1",
                  f"before={cron_before!r} after={cron_after!r}")
            # --- the scheduled-backup cron entry, read the way a router gets it:
            # the boot path (`start_service`, through a restart), not the verb an
            # operator types. The suite asserted the probe line above and this line
            # never, so a boot-time install that quietly wrote nothing stayed green
            # - which is exactly how the broken install survived until an operator
            # noticed. `off` is the shipped default, so the count must be zero
            # before anything is set.
            ok, out = ser.command(
                "grep -c 9router-go-backup /etc/crontabs/root", "#")
            backup_cron_default = last_line(out).strip() if ok else "?"
            check("the default (off) schedule installs no backup cron line",
                  backup_cron_default == "0",
                  f"count={backup_cron_default!r}")
            ser.command("uci set 9router-go.main.backup_schedule=daily; "
                        "uci commit 9router-go", "#")
            ser.command("/etc/init.d/9router-go restart; sleep 2", "#", 120)
            ok, out = ser.command(
                "grep -c 9router-go-backup /etc/crontabs/root", "#")
            backup_cron_set = last_line(out).strip() if ok else "?"
            check("a daily schedule installs exactly one backup cron line",
                  backup_cron_set == "1", f"count={backup_cron_set!r}")
            # Turning the schedule off must remove the line: an operator who turned
            # the scheduled backup off is not left with a cron entry nobody asked
            # for, and this is the only place that removal is proven end to end.
            ser.command("uci set 9router-go.main.backup_schedule=off; "
                        "uci commit 9router-go", "#")
            ser.command("/etc/init.d/9router-go restart; sleep 2", "#", 120)
            ok, out = ser.command(
                "grep -c 9router-go-backup /etc/crontabs/root", "#")
            backup_cron_off = last_line(out).strip() if ok else "?"
            check("schedule=off removes the backup cron line",
                  backup_cron_off == "0", f"count={backup_cron_off!r}")
            # --- the installed cron entry must actually execute ---
            # Both suites assert the probe line by count (grep -c ... = 1) and
            # never run it, so an entry that installs, counts right and fires
            # nothing - a schedule no minute ever matches, a table the cron
            # daemon was never told about - reports a green pass on both CI
            # images. The probe's own observable output is the failures marker a
            # healthy run clears: stage a stale marker, then wait one cron
            # interval, which is what the entry's own `* * * * *` field names.
            # The staged state is asserted too, because a marker that could not
            # be written is indistinguishable from one cron cleared, and gateway
            # health is the precondition: only a probe that can answer clears
            # the marker, so a wedged gateway would otherwise fail this for a
            # reason that has nothing to do with cron.
            ok, out = wait_health(ser, args.port)
            ok2, cron = ser.command(
                "printf '1\\n' > /var/run/9router-go-healthcheck.failures; "
                "staged=0; [ -f /var/run/9router-go-healthcheck.failures ] && "
                "staged=1; "
                "i=0; gone=0; while [ $i -lt 130 ]; do "
                "[ -f /var/run/9router-go-healthcheck.failures ] || "
                "{ gone=1; break; }; i=$((i+1)); sleep 1; done; "
                "echo WAITED=${i}s STAGED=$staged GONE=$gone; "
                "test -f /var/run/9router-go-healthcheck.failures && "
                "echo MARKER=present || echo MARKER=absent", "#", 300)
            check("the installed cron entry executes",
                  ok and ok2 and "STAGED=1" in cron and "GONE=1" in cron,
                  out + "\n" + cron)
            ok, out = ser.command("uci get 9router-go.main.jwt_secret", "#")
            secret_after = last_line(out).strip() if ok else ""
            check("a reinstall keeps the generated JWT secret",
                  secret_before != "" and secret_before == secret_after,
                  f"before={len(secret_before)} chars, after={len(secret_after)} chars")
            ok, out = ser.command_retry(
                "/etc/init.d/9router-go status", r"(?m)^\s*running\s*$", 8)
            check("the service is running after a reinstall", ok, out)
            # --- the upgrade path: a newer .ipk over the installed one ---
            # docs/OPENWrt.md (Upgrade contracts) documents the package-wins
            # rule: the runtime copy is replaced whenever the recorded version
            # differs, and the package always wins - a downgrade included,
            # because the comparison is an inequality and not a "newer" test.
            # Everything above installs and reinstalls ONE version, so nothing
            # on a real image proves the path an operator actually takes
            # between releases. The newer package was built on the host before
            # the boot; it is served from its own directory so the feed one
            # above stays untouched.
            up_httpd = serve_dir(os.path.dirname(upgraded_ipk), free_port())
            up_port = up_httpd.server_address[1]
            up_size = os.path.getsize(upgraded_ipk)
            ok, out = ser.command(
                f"wget -O /tmp/gw-up.ipk http://10.0.2.2:{up_port}/"
                f"9router-go_{next_version}_x86_64.ipk >/dev/null 2>&1; "
                "echo SZ=$(wc -c </tmp/gw-up.ipk)", "#", 300)
            got = re.search(r"SZ=(\d+)", out)
            check("fetch the upgraded ipk",
                  got is not None and int(got.group(1)) == up_size, out)
            # opkg prints "Upgrading 9router-go on root from <old> to <new>"
            # for a file whose version differs from the installed one, and
            # answers "is up to date" for the same version - which is why the
            # reinstall proven above took the remove-first path. Both lines
            # are asserted so a version collision cannot pass as an upgrade.
            ok, out = ser.command("opkg install /tmp/gw-up.ipk 2>&1; "
                                  "echo INSTALL_RC=$?", "#", timeout=300)
            got = re.search(r"INSTALL_RC=(\d+)", out)
            check("opkg installs the newer package over the old",
                  got is not None and got.group(1) == "0"
                  and "Upgrading 9router-go" in out
                  and f"to {next_version}" in out
                  and "Configuring 9router-go" in out, out)
            # The recorded version: postinst writes PKG_VERSION whenever the
            # record differs, which is the contract the page documents. A
            # record left at the old version is an operator with no way to
            # know which build is live, and every later upgrade comparing
            # against it starts from a lie.
            ok, out = ser.command("cat /etc/9router-go/runtime-version", "#")
            check("the runtime copy records the new version",
                  ok and last_line(out).strip() == next_version,
                  f"recorded={last_line(out).strip()!r} want={next_version!r}")
            # The replacement itself, in the guest's own log: postinst names
            # the version it replaced when the record differs - the swap the
            # contract is about, as opposed to the record written after it.
            ok, out = ser.command(
                "logread | grep -c 'replacing with package'", "#")
            check("postinst logged the runtime-copy replacement",
                  ok and last_line(out).strip() != "0", out)
            # The service survives the upgrade: postinst restarts it, and the
            # gateway needs a few seconds to bind after that.
            ok, out = ser.command_retry(
                "/etc/init.d/9router-go status", r"(?m)^\s*running\s*$", 8)
            check("the service runs the upgraded package", ok, out)
            ok, out = wait_health(ser, args.port)
            check("the upgraded gateway answers /health",
                  ok and "OK=1" in out, out)
            # --- open_lan: the LAN rule is added and removed by a restart ---
            ser.command("uci set 9router-go.main.open_lan=1; uci commit 9router-go", "#")
            ser.command("/etc/init.d/9router-go restart; sleep 2", "#")
            ok, out = ser.command(
                "uci show firewall | grep -c 9router-go-allow-lan", "#")
            check("open_lan=1 adds one LAN rule",
                  ok and last_line(out).strip() == "1", out)
            ser.command("uci set 9router-go.main.open_lan=0; uci commit 9router-go", "#")
            ser.command("/etc/init.d/9router-go restart; sleep 2", "#")
            ok, out = ser.command(
                "uci show firewall | grep -c 9router-go-allow-lan", "#")
            check("open_lan=0 removes it again",
                  ok and last_line(out).strip() == "0", out)
            # --- removal leaves no daemon, no cron line, no rule, and the database ---
            # luci-app-9router-go Depends on the gateway, so it has to be removed
            # first or opkg refuses with a dependency error.
            ser.command("opkg remove luci-app-9router-go 2>&1 | tail -2", "#")
            ok, out = ser.command("opkg remove 9router-go 2>&1; echo REMOVE_RC=$?", "#", 300)
            # The exit status cannot carry this one: busybox opkg answers 0 both
            # for a real removal and for "No packages removed." (measured on
            # 18.06.9 and 23.05.5), and the absence of an error string says
            # nothing either — a remove that removed nothing passes it. The
            # success line is the observable, the way the install checks above
            # read "Configuring <package>".
            check("opkg remove 9router-go",
                  ok and "Removing package 9router-go" in out
                  and "Collected errors" not in out, out)
            ok, out = ser.command(
                f"wget -qO- http://127.0.0.1:{args.port}/health >/dev/null 2>&1; echo rc=$?", "#")
            check("removal stops the gateway",
                  "rc=0" not in last_line(out), out)
            ok, out = ser.command(
                "grep -q 9router-go-healthcheck /etc/crontabs/root; echo rc=$?", "#")
            check("removal clears the probe cron entry",
                  "rc=1" in last_line(out), out)
            ok, out = ser.command(
                "uci show firewall | grep -c 9router-go-allow-lan", "#")
            check("removal clears the LAN rule",
                  ok and last_line(out).strip() == "0", out)
            ok, out = ser.command(
                "test -f /opt/9router/db/data.sqlite; echo rc=$?", "#")
            got = re.search(r"rc=(\d+)", out)
            # The same echo trap as the two checks above: `&& echo DBKEPT` names
            # a marker the console echo of the command carries whether or not the
            # database survived, so docs/OPENWRT.md's "a database left in place"
            # was an assertion that could not fail. Read the exit status.
            check("removal keeps the database",
                  got is not None and got.group(1) == "0", out)

        except BootFailure:
            # The summary below reports the failure and exits non-zero; this handler
            # exists so the `finally` teardown runs and control reaches the summary
            # instead of unwinding out of main with no report.
            pass

        finally:
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
            # launch() tees QEMU's stderr to a file, and the only readers were the
            # KVM -> TCG retry: a QEMU that dies mid-suite or a bad image reported
            # serial output alone. Close the handle here so the tail below reads
            # everything QEMU wrote, on the success path as well as the failure.
            qemu_err_fh.close()

        print("\n==== summary ====", flush=True)
        if failures:
            print(f"FAILED: {len(failures)} check(s): {', '.join(failures)}")
            print("\n---- last serial output ----")
            print(ser.dump()[-4000:])
            # The diagnosis for a failure that never reached the guest lives in
            # QEMU's stderr — a drive that cannot open, a bad accelerator, a
            # truncated image — and serial alone cannot show it.
            print("\n---- qemu stderr ----")
            try:
                print(open(qemu_err_path).read()[-2000:])
            except OSError as err:
                print(f"(qemu stderr unreadable: {err})")
            sys.exit(1)
        print("ALL CHECKS PASSED")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    main()
