#!/usr/bin/env python3
"""Exercise the OpenWrt helpers' shell logic without a router.

`openwrt-vm-test.py` proves the package installs and starts on a real 18.06
image, but it costs a 273 MB download and a VM boot, so it runs once per PR and
cannot afford to run a helper three times to check an idempotency bug. That gap
is how the firewall rule shipped non-idempotent: `uci add` creates an anonymous
section, so a lookup by `firewall.<name>` never matched and every start appended
another rule.

This harness copies the packaged scripts into a temp dir, points their `uci` and
`wget` calls at stubs by absolute path, and drives them through the settings a
router would supply. `postinst` and `prerm` are driven the same way, with their
absolute paths retargeted into the temp dir, because the install-time runtime
copy, the version gate that replaces it and the sysupgrade.conf append are the
package's riskiest lines and nothing but a router can see them. Running the real
script text is the point: a rewrite would test a second implementation nobody
ships.

The stub `uci` keeps a real config file and mimics the parts of uci the scripts
use (`add` anonymous sections, `set` on `@rule[-1]` and named sections, `get`,
`delete`, `show`, `commit`). It is a logic test, not a claim about uci fidelity.

Usage:
    scripts/python scripts/openwrt-shell-harness.py [--src openwrt]

`scripts/python` picks a Python that actually runs: on Windows the
`python3`/`python` on PATH can be the Microsoft Store stub, which exits
non-zero without executing anything. Run the suite through it, or put
`scripts/` on PATH and invoke the launcher as `python` -- it skips a
candidate that resolves back to itself, so that form terminates.
"""

import argparse
import json
import os
import re
import signal
import shutil
import subprocess
import sys
import tempfile
import time

UCI_STUB = r'''import os, re, sys

db = os.environ["UCI_DB"]

def load():
    rows = []
    if os.path.exists(db):
        for line in open(db):
            line = line.rstrip("\n")
            if not line or "=" not in line or "." not in line:
                continue
            sect, rest = line.split(".", 1)
            if "=" not in rest:
                continue
            opt, val = rest.split("=", 1)
            rows.append([sect, opt, val])
    return rows

def save(rows):
    with open(db, "w") as fh:
        for sect, opt, val in rows:
            fh.write("%s.%s=%s\n" % (sect, opt, val))

def order(rows):
    seen = []
    for sect, _, _ in rows:
        if sect not in seen:
            seen.append(sect)
    return seen

def resolve(rows, ref):
    # The scripts write both `@rule[-1]` and `firewall.@rule[-1]`, and address
    # existing sections as `firewall.cfg0001`. Strip the config prefix once so
    # every form resolves against the section ids the stub stores.
    if "." in ref:
        head, tail = ref.split(".", 1)
        if head == "firewall" and (tail.startswith("@") or tail in order(rows)):
            ref = tail
        elif tail in order(rows):
            # Any other config (`9router-go.main.data_dir`): the harness stores
            # those as a section named after the UCI section, so the lookup only
            # has to drop the config prefix.
            ref = tail
    m = re.match(r"^@[^\[]+\[(-?\d+)\]$", ref)
    if m:
        secs = order(rows)
        if not secs:
            return None
        idx = int(m.group(1))
        if idx < 0:
            idx += len(secs)
        return secs[idx] if 0 <= idx < len(secs) else None
    return ref if ref in order(rows) else None

def main(argv):
    args = [a for a in argv[1:] if a != "-q"]
    if not args:
        return 1
    cmd, rest = args[0], args[1:]
    rows = load()

    if cmd == "get":
        parts = rest[0].split(".")
        if len(parts) == 1:
            return 0 if order(rows) else 1
        sect = resolve(rows, ".".join(parts[:-1]))
        if sect is None:
            return 1
        for s, o, v in rows:
            if s == sect and o == parts[-1]:
                sys.stdout.write(v + "\n")
                return 0
        return 1

    if cmd == "add":
        existing = order(rows)
        n = len([s for s in existing if s.startswith("cfg")])
        name = "cfg%04d" % (n + 1)
        rows.append([name, "__type", "rule"])
        save(rows)
        sys.stdout.write(name + "\n")
        return 0

    if cmd == "set":
        # uci accepts both `set key=value` (the form the scripts use) and
        # `set key value`; handle both so the stub is not the reason a test fails.
        if "=" in rest[0]:
            target, value = rest[0].split("=", 1)
        else:
            target, value = rest[0], rest[1]
        parts = target.split(".")
        if len(parts) == 2:
            scope, opt = parts
        else:
            scope, opt = ".".join(parts[:-1]), parts[-1]
        sect = resolve(rows, scope)
        if sect is None:
            return 1
        for row in rows:
            if row[0] == sect and row[1] == opt:
                row[2] = value
                break
        else:
            rows.append([sect, opt, value])
        save(rows)
        return 0

    if cmd == "delete":
        sect = resolve(rows, rest[0])
        if sect is None:
            return 1
        save([r for r in rows if r[0] != sect])
        return 0

    if cmd == "show":
        # Every section in this stub belongs to the one config, so `show` prints
        # them all with the config name prefix, exactly as `uci show firewall`
        # does. Filtering by the section name here was wrong: sections are
        # anonymous ids (cfgNNNN), never equal to the config name.
        scope = rest[0] if rest else "firewall"
        for s, o, v in rows:
            if o == "__type":
                continue
            sys.stdout.write("%s.%s.%s='%s'\n" % (scope, s, o, v))
        return 0

    if cmd == "commit":
        # UCI_COMMIT_FAIL makes `commit` answer non-zero, the way a real
        # uci does on a read-only /etc or a full overlay: the two scripts
        # discard its status today, and a case has to be able to force it.
        if os.environ.get("UCI_COMMIT_FAIL"):
            return 1
        return 0

    return 1

sys.exit(main(sys.argv))
'''

# Resolve the interpreter once, in Python, and bake it into the wrapper. This
# removes PATH lookup from the equation entirely, which matters on Windows where
# a POSIX shell's PATH handling differs from the process environment's.
UCI_WRAPPER = '''#!/bin/sh
# A test can force one option value without teaching the stub every
# config shape: UCI_PORT answers the gateway port lookup, so the health
# probe can be run against a value uci would never store. UCI_BACKOFF answers
# healthcheck_backoff the same way.
printf '%s\n' "$*" >> "${{UCI_CALLS:-/dev/null}}"
case "$*" in
  *9router-go.main.port*)
    if [ -n "$UCI_PORT" ]; then printf '%s\n' "$UCI_PORT"; exit 0; fi ;;
  *9router-go.main.host*)
    if [ -n "$UCI_HOST" ]; then printf '%s\n' "$UCI_HOST"; exit 0; fi ;;
*9router-go.main.healthcheck_backoff*)
    if [ -n "$UCI_BACKOFF" ]; then printf '%s\n' "$UCI_BACKOFF"; exit 0; fi ;;
*9router-go.main.healthcheck_threshold*)
    if [ -n "$UCI_THRESHOLD" ]; then printf '%s\n' "$UCI_THRESHOLD"; exit 0; fi ;;
*9router-go.main.healthcheck_timeout*)
    if [ -n "$UCI_TIMEOUT" ]; then printf '%s\n' "$UCI_TIMEOUT"; exit 0; fi ;;
  *9router-go.main.healthcheck*)
    if [ -n "$UCI_HEALTHCHECK" ]; then printf '%s\n' "$UCI_HEALTHCHECK"; exit 0; fi ;;
  *9router-go.main.enabled*)
    if [ -n "$UCI_ENABLED" ]; then printf '%s\n' "$UCI_ENABLED"; exit 0; fi ;;
esac
exec "{python}" "{stub}" "$@"
'''

WGET_WRAPPER = '''#!/bin/sh
printf '%s\n' "$*" > "$WGET_STATUS.args"
exit "$(cat "$WGET_STATUS")"
'''

LOGGER_WRAPPER = '''#!/bin/sh
# Recorded, not discarded: a warning specified as "log plus echo" has to prove
# both halves, and the echo half alone is what a failed check saw before.
printf '%s\n' "$*" >> "$LOGGER_FILE"
exit 0
'''

LUCI_STUB = r'''-- Stub LuCI environment: loads the shipped CBI form and drives the named
-- field, printing what the form stores, what it refuses, and what the UCI
-- option holds once the round is over. A stub, not a reimplementation: the
-- shipped main.lua text runs as-is.
--
--   lua5.1 stub.lua main.lua <field> [value]   # a submission carrying <value>
--   lua5.1 stub.lua main.lua <field> --dual [value]   # write(section) with
--                                          # no value: formvalue submits
--   LUCI_STUB_UCI=<old value>              # what UCI held before the round
local noop = function() end
local V = {write = noop}
V.formvalue = noop
-- the shipped generations' default validate hands the value back
V.validate = function(self, value) return value end
V.__index = function() return noop end
local options = {}
local Section = {option = function(self, klass, name)
	local o = setmetatable({option = name}, {__index = function(t, k)
		local v = V[k]
		if v ~= nil then return v end
		return noop
	end})
	function o.formvalue(self, section) return self.submitted end
	options[name] = o
	return o
end}
Section.__index = function() return noop end
local function new_map()
	local m = {}
	function m.section(self) return setmetatable({}, {__index = Section}) end
	return setmetatable(m, {__index = function() return noop end})
end
Map = new_map
Value = V
translate = function(s) return s end
Flag, ListValue = V, V
SimpleSection, NamedSection = {}, {}
-- The UCI option this field edits: write sets it, remove deletes it, and
-- what is printed is what the next Save reads back.
local field = arg[2]
local uci = {}
local preload = os.getenv("LUCI_STUB_UCI")
if preload and preload ~= "" then
	uci[field] = preload
end
local stored
V.write = function(self, section, value)
	-- the base write stores what it is handed, an empty string included
	stored = value
	uci[self.option] = value
end
V.remove = function(self, section)
	-- AbstractValue.remove, the platform's own delete: uci delete
	uci[self.option] = nil
end

local ok, err = pcall(assert(loadfile(arg[1])))
if not ok then
	io.write("PARSE|", tostring(err), "\n")
	os.exit(0)
end
local o = assert(options[field], "no " .. field .. " field")

stored = nil
local error_msg
local dual = (arg[3] == "--dual")
local submitted = dual and arg[4] or arg[3]
o.submitted = submitted
if dual then
	-- a generation that calls write(section) with no value: the submission
	-- is read from formvalue, the dual arity the shipped guards support
	o:write("main")
elseif submitted ~= nil and submitted ~= "" then
	-- parse() validates a non-empty formvalue before writing it
	local value, val_err = o:validate(submitted, "main")
	error_msg = val_err
	if value ~= nil then
		o:write("main", value)
	end
elseif submitted == "" then
	-- a cleared field submits empty, and the base write stores what it is
	-- handed, so the field's own guard decides what happens to the stored
	-- option — that decision is what these cases pin
	o:write("main", "")
end
io.write("STORED|", stored or "-", "\n")
io.write("UCI|", uci[field] or "-", "\n")
io.write("ERROR|", error_msg or "-", "\n")
'''

# Stub LuCI environment for the shipped controller: the controller text is
# dofile'd against these globals, so nothing under test is reimplemented
# here. The action endpoint's answer is captured exactly as luci.http.write
# hands it over, and the asserted file argument stays whatever the
# controller spells: this stub never rewrites the paths the controller
# names, because the predictable /tmp path one action redirects through is
# the defect a case proves, and retargeting it would hide the evidence.
LUCI_CONTROLLER_STUB = r'''local captured = {}

-- module() re-environments the chunk in the platform's Lua; a no-op here
-- keeps the controller's definitions on _G, where the probe below reaches
-- them.
function module(name, ...) return end
function entry(...) return end
function cbi(...) return end
function call(...) return end
function translate(s) return s end
translate_ = translate

local fs_stub = {}
function fs_stub.access(path) return false end
function fs_stub.readfile(path) return nil end
function fs_stub.unlink(path) return true end
package.preload["nixio.fs"] = function() return fs_stub end

luci = {
	http = {
		formvalue = function(name)
			if name == "action" then
				return os.getenv("LUCI_ACTION")
			end
			return nil
		end,
		status = function(code, message)
			table.insert(captured, tostring(code) .. " " .. tostring(message))
		end,
		prepare_content = function(ctype) end,
		write = function(body)
			table.insert(captured, tostring(body))
		end,
	},
}

dofile(arg[1])

local action = service_action
if action then
	action()
end
io.write(table.concat(captured, "\n"), "\n")
'''


LUCI_CTRL_STUB = r'''-- Stub LuCI controller environment: loads the shipped controller and drives
-- service_action with a canned os.execute status and helper output, printing
-- the JSON the endpoint writes. The shipped controller text runs as-is.
--
--   lua5.1 stub.lua controller.lua <action> <rc> [helper-output] [pid]
--
-- os.execute answers <rc>, which is Lua 5.1's raw system() status: a command
-- that exited 1 answers 256. run_backup does not use it: it io.popen's the
-- helper with an appended `printf` carrying the status line, so the popen
-- override answers [helper-output] followed by that line with <rc> as the
-- status - the exact bytes a real run produces. The pid file answers [pid]
-- when one is given. LUCI_STUB_PID_EMPTY_FIRST=n makes the first n reads of
-- the pid file answer empty — the truncate window the init leaves before
-- procd spawns — so a case can prove the controller re-reads after a start.
-- Those are the whole input the page's badge reads, so they are what the
-- stub varies.
--
-- module() is the chunk's own call. The stub has already built the module
-- table and set it as the chunk's environment, so the call is a no-op; on a
-- 5.2+ interpreter there is no module() to call at all.
local action = arg[2]
local rc = tonumber(arg[3]) or 0
local helper_out = arg[4] or ""
local pidfile_out = arg[5] or ""
local pid_empty_first = tonumber(os.getenv("LUCI_STUB_PID_EMPTY_FIRST") or "0")
local pid_reads = 0

local commands = {}
local written = ""

os.execute = function(cmd)
	commands[#commands + 1] = cmd
	return rc
end

local RC_TAG = "9router-go-backup rc "
io.popen = function(cmd)
	commands[#commands + 1] = cmd
	local body = helper_out ~= "" and (helper_out .. "\n") or ""
	return {
		read = function(self, fmt) return body .. RC_TAG .. rc .. "\n" end,
		close = function(self) end,
	}
end

local fs = {}
fs.access = function(path) return true end
fs.readfile = function(path)
	if path == "/tmp/9router-go-backup.out" then
		return helper_out ~= "" and helper_out or nil
	end
	if path == "/var/run/9router-go.pid" then
		pid_reads = pid_reads + 1
		if pid_reads <= pid_empty_first then
			return nil
		end
		return pidfile_out ~= "" and (pidfile_out .. "\n") or nil
	end
	return nil
end
fs.unlink = function(path) end
package.preload["nixio.fs"] = function() return fs end

luci = {http = {}}
luci.http.formvalue = function() return action end
luci.http.status = function() end
luci.http.prepare_content = function() end
luci.http.write = function(s) written = written .. s end

module = function() end

local name = "luci.controller.9router-go"
local m = setmetatable({}, {__index = _G})
package.loaded[name] = m

local path = arg[1]
local fh = io.open(path, "r")
if not fh then
	io.write("PARSE|cannot read ", path, "\n")
	os.exit(0)
end
local text = fh:read("*a")
fh:close()

local f
if _VERSION == "Lua 5.1" then
	f = assert(loadstring(text, path))
	setfenv(f, m)
else
	f = assert(load(text, path, "t", m))
end
f()

local ctrl = package.loaded[name]
if type(ctrl) ~= "table" or type(ctrl.service_action) ~= "function" then
	io.write("PARSE|the controller defines no service_action\n")
	os.exit(0)
end
ctrl.service_action()
io.write("BODY|", written, "\n")
io.write("CMDS|", table.concat(commands, "@"), "\n")
'''
# Stub LuCI environment for the shipped overview template. The template's
# own preamble runs unmodified against it and prints the address the
# dashboard link is built from, so what the cases assert is the shipped
# text rather than a reimplementation of its logic. The pid file and the
# version record the template reads answer nothing here, which leaves the
# address decision the only thing the preamble exercises.
LUCI_VIEW_STUB = r'''local fs_stub = {}
function fs_stub.readfile(path) return nil end
function fs_stub.access(path) return false end
package.preload["nixio.fs"] = function() return fs_stub end

local uci_stub = {}
uci_stub.cursor = function()
	return {
		get = function(self, config, section, option)
			local names = {
				port = "LUCI_OPT_PORT",
				host = "LUCI_OPT_HOST",
				data_dir = "LUCI_OPT_DATA_DIR",
			}
			local v = os.getenv(names[option] or "")
			if v and v ~= "" then return v end
			return nil
		end,
	}
end
package.preload["luci.model.uci"] = function() return uci_stub end

local http_stub = {}
http_stub.getenv = function(name)
	return os.getenv(name) or nil
end
package.preload["luci.http"] = function() return http_stub end

function url(...) return "/cgi-bin/luci/admin/services/9router-go/action" end
function translate(s) return s end

dofile(arg[1])
'''




def write(path, text, mode=0o755):
    with open(path, "w", newline="\n") as fh:
        fh.write(text)
    os.chmod(path, mode)


def sh_path(path):
    """Forward-slash form of a path.

    A Windows path reaching `eval` inside the scripts loses its backslashes:
    eval treats backslash as an escape, so "C:\\Users\\x" becomes "C:Usersx".
    Every path handed to generated shell text goes through here. POSIX paths
    pass through unchanged.
    """
    return path.replace(os.sep, "/").replace("\\", "/")


def shquote(value):
    """Return `value` as a single-quoted shell literal.

    Every CFG injection site passes through this, so a value carrying a space,
    a single quote or a `$` reaches the init script byte-exact instead of being
    re-interpreted by the shell. The empty string becomes `''`, which keeps a
    value visibly set in the config file (the init's `config_get … ''` default
    is only consulted when the option is absent, not when it is present and
    empty).
    """
    return "'" + value.replace("'", "'\\''") + "'"


def run(cmd, env, cwd=None):
    return subprocess.run(cmd, env=env, cwd=cwd, capture_output=True, text=True)


def text_of(path):
    """A file's text, or None when it is not there.

    A case that reads a file the shipped script may not have written — the
    crontab table on an image with no cron package — has to report a named
    FAIL and keep the summary. `open()` instead ends the whole run in a
    traceback before the summary prints, and a crash that skips the summary
    costs more than the case it took with it.
    """
    return open(path).read() if os.path.exists(path) else None


# The only bytes a spliced path may hold. The suite builds shell text by
# substituting paths into it, and a byte outside this set — a space above all —
# word-splits inside the scripts' `eval` or a redirection, so the run dies
# mid-file with no summary. Windows profiles with spaces are normal, so the
# answer is to refuse early and name the variable, not to fail at case 300.
SAFE_PATH_BYTES = set(
    "abcdefghijklmnopqrstuvwxyz"
    "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
    "0123456789"
    "._/-"
)

# Every packaged script this suite drives, and the LuCI tree's two own scripts.
# `--src` is checked for a DIRECTORY, which is not the same thing: the LuCI app
# directory, `scripts/` and an empty directory all pass, and the first open
# below then dies with a FileNotFoundError - no case runs and no
# harness-authored message explains why. The list is the harness's own contract,
# so a wrong directory fails with one line the way a bad argument does.
PACKAGED_SCRIPTS = (
    "9router-go.init",
    "9router-go-healthcheck",
    "9router-go-backup",
    "9router-go-feed",
    "9router-go.wrapper",
    "9router-go.keep.d",
    "postinst",
    "prerm",
    "luci-app-9router-go/postinst",
    "luci-app-9router-go/postrm",
)


def sections(db):
    out = {}
    if not os.path.exists(db):
        return out
    for line in open(db):
        line = line.rstrip("\n")
        if "=" not in line or "." not in line:
            continue
        sect, rest = line.split(".", 1)
        if "=" not in rest:
            continue
        opt, val = rest.split("=", 1)
        out.setdefault(sect, {})
        if opt != "__type":
            out[sect][opt] = val
    return out


def rules_named(db, name):
    return sum(1 for o in sections(db).values() if o.get("name") == name)


def ports_named(db, name):
    return [o.get("dest_port") for o in sections(db).values() if o.get("name") == name]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", default="openwrt", help="packaging directory")
    args = ap.parse_args()
    src = os.path.abspath(args.src)
    if not os.path.isdir(src):
        sys.exit("no packaging directory at %s" % src)
    # A directory is not enough: the LuCI app directory, `scripts/` and an empty
    # directory all pass the isdir check above, and the first open below then
    # dies with a raw traceback - zero cases run and nothing says why. Name the
    # scripts this suite drives instead.
    missing = [name for name in PACKAGED_SCRIPTS
               if not os.path.isfile(os.path.join(src, name))]
    if missing:
        sys.exit("no packaging scripts in %s (missing %s)" % (src, ", ".join(missing)))

    sh = shutil.which("sh")
    if not sh:
        print("SKIP: no POSIX shell on PATH")
        return 0

    cases = []

    def case(name, ok, detail=""):
        cases.append((name, bool(ok), detail))

    tmp = tempfile.mkdtemp(prefix="openwrt-harness-")
    # Every path the suite splices into generated shell text is built from this
    # directory or from --src. A byte outside SAFE_PATH_BYTES — a space in
    # TMPDIR or in the checkout path — makes the run die mid-file with no
    # summary, so refuse before any case runs and name what to change.
    for label, path in (("TMPDIR", tmp), ("--src", src)):
        for ch in path:
            if ch not in SAFE_PATH_BYTES:
                print(
                    "harness refuses to run: %s (%s) holds %r, and every spliced "
                    "path reaches generated shell text. Set TMPDIR to a directory "
                    "whose path uses only A-Z a-z 0-9 . _ - / and run again."
                    % (label, path, ch), file=sys.stderr)
                sys.exit(2)
    try:
        bindir = os.path.join(tmp, "bin")
        os.makedirs(bindir)
        stub = os.path.join(bindir, "uci_stub.py")
        write(stub, UCI_STUB, 0o644)
        uci = os.path.join(bindir, "uci")
        write(uci, UCI_WRAPPER.format(python=sh_path(sys.executable), stub=sh_path(stub)))
        wget = os.path.join(bindir, "wget")
        write(wget, WGET_WRAPPER)
        logger_stub = os.path.join(bindir, "logger")
        logger_file = os.path.join(tmp, "logger.log")
        write(logger_stub, LOGGER_WRAPPER)

        db = os.path.join(tmp, "uci.db")
        empty = os.path.join(tmp, "empty.db")
        write(empty, "", 0o644)
        data_dir = os.path.join(tmp, "data")
        os.makedirs(os.path.join(data_dir, "db"))
        status = os.path.join(tmp, "wget.status")
        write(status, "1\n", 0o644)
        # The init/prerm guard now tests for the firewall config file rather
        # than `uci get firewall`, so give the harness one.
        # The health probe asks procd whether the service is running, and
        # restarts it when the threshold is reached. Both are stubbed: a
        # flag file answers `status`, and `restart` appends to a log.
        running_flag = os.path.join(tmp, "running")
        restart_log = os.path.join(tmp, "restarts.log")
        initd_calls = os.path.join(tmp, "initd-calls.log")
        initd_stub = os.path.join(tmp, "initd-9router-go")
        # The stub's `status` output is read from INITD_STATUS_OUT so the
        # harness can present each of the verdicts a real rc.common release
        # produces: bare `running` on 21.02+, `not running` when the service
        # is stopped, and the help text a 18.06/19.07 `status` call returns
        # because that action is not registered there.
        write(initd_stub,
              "#!/bin/sh\n"
              'printf "%s\n" "$1" >> "' + sh_path(initd_calls) + '"\n'
              'case "$1" in\n'
              '  status)\n'
              "    if [ -n \"${INITD_STATUS_OUT+x}\" ]; then printf '%s\\n' \"$INITD_STATUS_OUT\";\n"
              '    elif [ -f "' + sh_path(running_flag) + '" ]; then echo running; else echo "not running"; fi ;;\n'
              '  restart) echo x >> "' + sh_path(restart_log) + '"; exit "${INITD_RESTART_RC:-0}" ;;\n'
              "esac\n")
        # The health-check cron entry lives in /etc/crontabs/root; pointing the
        # scripts at a temp directory is what lets a case assert the file.
        crontab_dir = os.path.join(tmp, "crontabs")
        # The cron service script and the rc.d dir it is enabled through. An
        # image with no cron package installs the watchdog and runs nothing,
        # so both have to be presentable either way.
        varun_dir = os.path.join(tmp, "var", "run")
        os.makedirs(varun_dir, exist_ok=True)
        cron_initd = os.path.join(tmp, "initd-cron")
        rcd_dir = os.path.join(tmp, "rc.d")
        os.makedirs(rcd_dir, exist_ok=True)
        write(cron_initd,
              "#!/bin/sh\n"
              'case "$1" in\n'
              "  restart) exit 0 ;;\n"
              "  *) exit 0 ;;\n"
              "esac\n", 0o755)
        os.symlink(cron_initd, os.path.join(rcd_dir, "S90cron"))
        crontab_dir = os.path.join(tmp, "crontabs")
        os.makedirs(crontab_dir, exist_ok=True)
        # 9router-go-feed asks opkg what is installed and whether a CA bundle
        # exists before it registers an https feed.
        opkg_installed = os.path.join(tmp, "opkg-installed.txt")
        write(opkg_installed, "", 0o644)
        ca_file = os.path.join(tmp, "ca-certificates.crt")
        # The other two places the bundle lives, which postinst already
        # checks: 19.07+ ships /etc/ssl/cert.pem, and some images keep the
        # bundle under /etc/pki.
        cert_pem = os.path.join(tmp, "cert.pem")
        pki_dir = os.path.join(tmp, "pki", "tls", "certs")
        os.makedirs(pki_dir, exist_ok=True)
        pki_ca = os.path.join(pki_dir, "ca-bundle.crt")
        # 9router-go-feed's detect_arch reads /etc/openwrt_release first. It is
        # absent on a Debian-family runner, so the sed branch was dead code and
        # every arch assertion depended on the opkg stub's answer instead: the
        # path was a fixture of the developer's machine, not of the case.
        openwrt_release = os.path.join(tmp, "openwrt_release")
        feeds_conf = os.path.join(tmp, "customfeeds.conf")
        opkg_stub = os.path.join(tmp, "opkg")
        write(opkg_stub,
              "#!/bin/sh\n"
              'case "$1" in\n'
              '  list-installed) [ -f "$OPKG_INSTALLED" ] && cat "$OPKG_INSTALLED"; exit 0 ;;\n'
              # OPKG_ARCH_OUT is the stub's print-architecture answer, so a
              # case can name a box whose opkg reports only `all`/`noarch`
              # (or nothing) instead of the constant x86_64: detect_arch's
              # fallback ends in `return 1` and do_add's refusal was
              # unreachable while the answer could never come back empty.
              '  print-architecture) printf \'%s\\n\' "${OPKG_ARCH_OUT-arch x86_64 1\narch all 100\n}"; exit 0 ;;\n'
              "esac\n"
              "exit 0\n")
        firewall_cfg = os.path.join(tmp, "firewall")
        write(firewall_cfg, "config defaults\n\toption input 'REJECT'\n", 0o644)

        env = dict(os.environ)
        env["UCI_DB"] = db
        env["OPKG_INSTALLED"] = opkg_installed
        env["LOGGER_FILE"] = logger_file
        env["WGET_STATUS"] = status

        init_text = open(os.path.join(src, "9router-go.init")).read()
        body = init_text.split("USE_PROCD=1", 1)[1].split("service_triggers()", 1)[0]

        # `-` rather than `:-` in the two config stubs below: an option that is
        # present but empty is a value, not an absent option — a LuCI form that
        # was never touched writes it, and so does a hand-edited
        # `option enabled ''` — and the read has to answer empty for it.
        # `:-` would hand back the init script's own default instead, which is
        # the one thing the stub must not do: it hides the empty read, so no
        # case could ever assert what the script does with one.
        #
        # config_load is the one stub that must be faithful rather than
        # permissive. rc.common's load is what fills the <section>_<option>
        # variables every config_get reads, and it is the whole difference
        # between a box configured `daily` and one reading the default: a
        # no-op made every read answer its default even when the case had
        # injected the value, which is the box state sync_backup_cron
        # mishandled — so its verb could not be pinned here at all. The load
        # copies the harness's CFG_* values under the rc.common names, so a
        # function dispatched without the call (what rc.common does to an
        # EXTRA_COMMANDS verb) reads defaults exactly as on a router, and one
        # that makes the call reads what the config holds.
        prelude = (
            "procd_open_instance() { :; }\n"
            "procd_close_instance() { :; }\n"
            "procd_set_param() { printf '%s\\n' \"$*\" >> \"${PROCD_LOG:-/dev/null}\"; }\n"
            # Recorded rather than answered with a no-op: the call is what
            # makes `uci commit 9router-go && reload_config` reload the service
            # on 21.02+, and a no-op let a deleted call ship green.
            "procd_add_reload_trigger() { printf '%s\\n' \"$*\" >> \"${TRIGGER_LOG:-/dev/null}\"; }\n"
            "logger() { :; }\n"
            "config_load() {\n"
            # `set` lists the injected CFG_* values as single-quoted literals,
            # so the eval is safe for a value carrying a space, a quote or a `$`.
            "  eval \"$(set | sed -n 's/^CFG_\\([A-Za-z0-9_]*\\)=\\(.*\\)$/export main_\\1=\\2/p')\"\n"
            "}\n"
            'config_get() { eval "$1=\\${$2_$3-$4}"; }\n'
            'config_get_bool() { eval "$1=\\${$2_$3-$4}"; }\n'
        )

        # Route the script's `uci`/`wget`/`firewall reload` calls at the stubs by
        # rewriting those tokens, so nothing depends on PATH inside the shell.
        def retarget(text):
            text = text.replace("uci -q ", '"%s" -q ' % sh_path(uci))
            text = text.replace("command -v uci", "test -x %s" % sh_path(uci))
            text = text.replace("command -v wget", "test -x %s" % sh_path(wget))
            text = text.replace("command -v tar", "test -x %s" % sh_path(shutil.which("tar") or "/bin/tar"))
            text = re.sub(r"\blogger -t\b", '"%s" -t' % sh_path(logger_stub), text)
            text = text.replace("wget -q ", '"%s" -q ' % sh_path(wget))
            text = text.replace("/etc/config/firewall", sh_path(firewall_cfg))
            # Recorded rather than replaced with `true`: a reload that runs
            # on an uncommitted config is a defect with no other observable,
            # so the replacement appends to $FW_RELOAD_LOG (/dev/null unless
            # a case sets it).
            # The redirections are part of the match: a replacement that
            # kept the shipped `>/dev/null` would clobber its own append
            # (both target fd 1, and the last one wins).
            text = re.sub(r"/etc/init\.d/firewall\s+reload\s*>/dev/null\s*2>&1\s*\|\|\s*true",
                          "printf 'x\\n' >> \"${FW_RELOAD_LOG:-/dev/null}\"", text)
            text = re.sub(r"/etc/init\.d/cron\s+restart", "true", text)
            text = text.replace("/etc/init.d/cron", sh_path(cron_initd))
            text = text.replace("/etc/rc.d", sh_path(rcd_dir))
            text = text.replace("/var/run", sh_path(varun_dir))
            text = text.replace("command -v opkg", "test -x %s" % sh_path(opkg_stub))
            text = text.replace("opkg list-installed", '"%s" list-installed' % sh_path(opkg_stub))
            text = text.replace("opkg print-architecture", '"%s" print-architecture' % sh_path(opkg_stub))
            text = text.replace("/etc/opkg/customfeeds.conf", sh_path(feeds_conf))
            text = text.replace("/etc/ssl/certs/ca-certificates.crt", sh_path(ca_file))
            text = text.replace("/etc/ssl/cert.pem", sh_path(cert_pem))
            text = text.replace("/etc/pki/tls/certs/ca-bundle.crt", sh_path(pki_ca))
            text = text.replace("/etc/openwrt_release", sh_path(openwrt_release))
            text = text.replace("/etc/crontabs", sh_path(crontab_dir))
            text = text.replace("/etc/init.d/9router-go", sh_path(initd_stub))
            return text

        # The one data_dir every case below injects unless it overrides it:
        # captured before _injected's parameter shadows the closed-over name.
        default_data_dir = data_dir

        def _injected(port, open_lan, mem_limit=0, nofile_limit=4096, log_level='info',
                      log_file='', log_format='text',
                      trust_proxy='0', trust_cloudflare='0',
                      trusted_proxies='',
                      api_key_secret='', machine_id_salt='',
                      auto_update_interval_hours='0', host='',
                      healthcheck='1', backup_schedule='off',
                      backup_time='03:30',
                      max_json_body_mb='0',
                      base_url='',
                      anthropic_base_url='', ninerouter_url='',
                      db_path='',
                      enabled='1', auto_update='0', data_dir=None):
            if data_dir is None:
                data_dir = default_data_dir
            return (
                "CFG_enabled=%s\n"
                "CFG_port=%s\n"
                "CFG_host=%s\n"
                "CFG_data_dir=%s\n"
                "CFG_auto_update=%s\n"
                "CFG_jwt_secret=''\n"
                "CFG_log_level=%s\n"
                "CFG_log_file=%s\n"
                "CFG_log_format=%s\n"
                "CFG_healthcheck=%s\n"
                "CFG_backup_schedule=%s\n"
                "CFG_backup_time=%s\n"
                "CFG_max_json_body_mb=%s\n"
                "CFG_base_url=%s\n"
                "CFG_anthropic_base_url=%s\n"
                "CFG_ninerouter_url=%s\n"
                "CFG_db_path=%s\n"
                "CFG_open_lan=%s\n"
                "CFG_trust_proxy=%s\n"
                "CFG_trust_cloudflare=%s\n"
                "CFG_trusted_proxies=%s\n"
                "CFG_api_key_secret=%s\n"
                "CFG_machine_id_salt=%s\n"
                "CFG_auto_update_interval_hours=%s\n"
                "CFG_mem_limit=%s\n"
                "CFG_nofile_limit=%s\n" % (enabled, port, shquote(host),
                                           shquote(data_dir),
                                           auto_update,
                                           shquote(log_level),
                                           shquote(log_file), shquote(log_format),
                                           healthcheck, shquote(backup_schedule),
                                           shquote(backup_time),
                                           shquote(max_json_body_mb),
                                           shquote(base_url),
                                           shquote(anthropic_base_url),
                                           shquote(ninerouter_url),
                                           shquote(db_path),
                                           open_lan, trust_proxy,
                                           trust_cloudflare,
                                           shquote(trusted_proxies),
                                           shquote(api_key_secret),
                                           shquote(machine_id_salt),
                                           shquote(auto_update_interval_hours),
                                           mem_limit, nofile_limit)
            )

        # One case passes its own value straight through (the empty data_dir),
        # so every caller below must forward it or the override is dropped.
        def start(open_lan, port, mem_limit=0, nofile_limit=4096, log_level='info',
                  log_file='', log_format='text',
                  trust_proxy='0', trust_cloudflare='0',
                  trusted_proxies='',
                  api_key_secret='', machine_id_salt='',
                  auto_update_interval_hours='0', host='',
                  healthcheck='1', backup_schedule='off', backup_time='03:30',
                  max_json_body_mb='0',
                  base_url='',
                  anthropic_base_url='', ninerouter_url='',
                  db_path='',
                  enabled='1', auto_update='0', data_dir=None,
                  retarget_default_dir=False):
            body_text = retarget(body)
            # The empty-data_dir case asserts the service falls back to the
            # shipped default, which does not exist on a read-only test image;
            # the same rewrite the backup helper's failing-uci case uses makes
            # the default writable there without hiding which value is used.
            if retarget_default_dir:
                body_text = body_text.replace("/opt/9router",
                                              sh_path(default_data_dir))
            injected = _injected(port, open_lan, mem_limit, nofile_limit,
                                 log_level, log_file, log_format,
                                 trust_proxy, trust_cloudflare,
                                 trusted_proxies,
                                 api_key_secret, machine_id_salt,
                                 auto_update_interval_hours, host,
                                 healthcheck, backup_schedule, backup_time,
                                 max_json_body_mb,
                                 base_url,
                                 anthropic_base_url, ninerouter_url,
                                 db_path,
                                 enabled, auto_update, data_dir)
            path = os.path.join(tmp, "start.sh")
            write(path, prelude + injected + body_text + "\nstart_service\n")
            procd_log = os.path.join(tmp, "procd.log")
            open(procd_log, "w").close()
            env2 = dict(env)
            env2["PROCD_LOG"] = procd_log
            r = run([sh, path], env2, cwd=tmp)
            r.procd = open(procd_log).read()
            return r

        # 1. three starts create exactly one rule
        ok, detail = True, ""
        for _ in range(3):
            r = start(1, "20130")
            if r.returncode != 0:
                ok, detail = False, "exit %d: %s" % (r.returncode, r.stderr[-300:])
                break
        n = rules_named(db, "9router-go-allow-lan")
        case("three starts create exactly one rule", ok and n == 1,
             detail or "found %d rules" % n)

        # 2. a port change updates the rule instead of adding another
        start(1, "20131")
        ps = ports_named(db, "9router-go-allow-lan")
        case("port change syncs the existing rule", ps == ["20131"], "ports: %r" % (ps,))
        case("port change does not duplicate the rule",
             rules_named(db, "9router-go-allow-lan") == 1,
             "found %d rules" % rules_named(db, "9router-go-allow-lan"))

        # 3. open_lan=0 removes the rule
        start(0, "20131")
        n = rules_named(db, "9router-go-allow-lan")
        case("open_lan=0 removes the rule", n == 0, "found %d rules" % n)

        # '01' passes the character guard and the switch below reads it as 1:
        # a zero-padded spelling turned the LAN rule on. The read is an exact
        # '0'/'1' match now, so '01' takes the option's default (off).
        start('01', "20130")
        n = rules_named(db, "9router-go-allow-lan")
        case("a zero-padded open_lan creates no rule", n == 0, "found %d rules" % n)

        # 4. duplicates left by an older package are all removed
        with open(db, "a") as fh:
            fh.write("cfg9000.name=9router-go-allow-lan\n")
            fh.write("cfg9000.dest_port=20130\n")
            fh.write("cfg9001.name=9router-go-allow-lan\n")
            fh.write("cfg9001.dest_port=20130\n")
        start(0, "20131")
        n = rules_named(db, "9router-go-allow-lan")
        case("open_lan=0 removes legacy duplicates", n == 0, "found %d rules" % n)
        # 4b. resource limits reach procd, and a malformed value reaches nothing.
        # GOMEMLIMIT is a soft heap ceiling rather than an address-space rlimit on
        # purpose: Go reserves a large virtual address space, so RLIMIT_AS kills
        # the process at startup. A non-numeric option must emit no variable at
        # all, because Go treats a malformed GOMEMLIMIT as a fatal start-up error.
        r = start(0, "20131", mem_limit=64, nofile_limit=4096)
        case("mem_limit becomes GOMEMLIMIT", "env GOMEMLIMIT=64MiB" in r.procd,
             "procd params: %r" % (r.procd,))
        case("nofile_limit sets soft and hard", "limits nofile=4096 4096" in r.procd,
             "procd params: %r" % (r.procd,))
        r = start(0, "20131", mem_limit=0, nofile_limit=0)
        case("zero limits emit nothing", "GOMEMLIMIT" not in r.procd and "limits" not in r.procd,
             "procd params: %r" % (r.procd,))
        r = start(0, "20131", mem_limit="lots", nofile_limit="many")
        case("malformed limits emit nothing",
             "GOMEMLIMIT" not in r.procd and "limits" not in r.procd,
             "procd params: %r" % (r.procd,))
        case("malformed limits do not abort start", r.returncode == 0,
             "exit %d, stderr %r" % (r.returncode, r.stderr[-200:]))
        # An oversized value reaches neither procd nor the Go runtime untouched:
        # Go throws `fatal error: malformed GOMEMLIMIT` on a number too large to
        # parse (9000000000000 MiB), and Linux rejects an NR_OPEN above
        # 1048576 with EINVAL — either way the service would not start. The
        # guard clamps both to the largest safe value and logs the change.
        r = start(0, "20131", mem_limit=9999999999999999, nofile_limit=9999999999999999)
        case("oversized mem_limit clamped",
             "env GOMEMLIMIT=1048576MiB" in r.procd,
             "procd params: %r" % (r.procd,))
        case("oversized nofile_limit clamped",
             "limits nofile=1048576 1048576" in r.procd,
             "procd params: %r" % (r.procd,))
        case("oversized limits do not abort start", r.returncode == 0,
             "exit %d, stderr %r" % (r.returncode, r.stderr[-200:]))
        r = start(0, "20131", mem_limit=9000000000000, nofile_limit=0)
        case("large mem_limit at the parser edge clamped",
             "env GOMEMLIMIT=1048576MiB" in r.procd,
             "procd params: %r" % (r.procd,))
        r = start(0, "20131", mem_limit=64, nofile_limit=1048576)
        case("nofile_limit at the ceiling passes through unchanged",
             "limits nofile=1048576 1048576" in r.procd and "GOMEMLIMIT=64MiB" in r.procd,
             "procd params: %r" % (r.procd,))
        # 4c. log_level round-trips from UCI into the gateway's environment.
        # The option ships in 9router-go.config, docs/OPENWRT.md and the LuCI
        # form, and the init script declared the variable and exported it, but
        # never read the option: every start exported an empty LOG_LEVEL and
        # the gateway fell back to its built-in default, so setting the level
        # did nothing. An empty option must export nothing (the gateway's own
        # default then applies), which is what the second case pins.
        r = start(0, "20131", log_level='debug')
        case("log_level becomes LOG_LEVEL", "env LOG_LEVEL=debug" in r.procd,
             "procd params: %r" % (r.procd,))
        r = start(0, "20131", log_level='')
        case("empty log_level exports nothing", "LOG_LEVEL" not in r.procd,
             "procd params: %r" % (r.procd,))
        case("empty log_level does not abort start", r.returncode == 0,
             "exit %d, stderr %r" % (r.returncode, r.stderr[-200:]))
        # An unknown level must export nothing and say so in logread: the LuCI
        # field is a ListValue, so only a hand edit can put a value the
        # gateway never reads into the environment, and the refusal is the
        # line an operator greps for when the level "did nothing".
        open(logger_file, "w").close()
        r = start(0, "20131", log_level='verbose')
        case("an unknown log_level exports nothing",
             "env LOG_LEVEL=" not in r.procd,
             "procd params: %r" % (r.procd,))
        case("an unknown log_level names the refused value in the log",
             "log_level 'verbose' is not a level the gateway has, "
             "exporting nothing" in
             (open(logger_file).read() if os.path.exists(logger_file) else ""),
             "logger: %r" % (open(logger_file).read()
                             if os.path.exists(logger_file) else None,))
        case("an unknown log_level does not abort start",
             r.returncode == 0 and r.stderr.strip() == "",
             "exit %d, stderr %r" % (r.returncode, r.stderr[-200:]))
        # 4d. LOG_FILE and LOG_FORMAT are opt-in: the default is stdout, which
        # procd pipes into logd, so a config that never asked for a file must
        # not get one. LOG_FORMAT is only passed through when it names a
        # format the gateway has — a typo reads like an absent option rather
        # than an unknown value the gateway has to reject.
        r = start(0, "20131", log_file='/tmp/9router.log')
        case("log_file becomes LOG_FILE", "env LOG_FILE=/tmp/9router.log" in r.procd,
             "procd params: %r" % (r.procd,))
        r = start(0, "20131", log_file='')
        case("empty log_file exports nothing", "LOG_FILE" not in r.procd,
             "procd params: %r" % (r.procd,))
        r = start(0, "20131", log_format='json')
        case("log_format json becomes LOG_FORMAT", "env LOG_FORMAT=json" in r.procd,
             "procd params: %r" % (r.procd,))
        r = start(0, "20131", log_format='text')
        case("log_format text becomes LOG_FORMAT", "env LOG_FORMAT=text" in r.procd,
             "procd params: %r" % (r.procd,))
        r = start(0, "20131", log_format='xml')
        case("an unknown log_format exports nothing", "LOG_FORMAT" not in r.procd,
             "procd params: %r" % (r.procd,))
        # An empty option is now expressible: the stub above reads a set-but-empty
        # value as empty rather than handing back the init's default, which is
        # what `uci` does for an option a LuCI form left blank. The case gate
        # exports nothing for it — the same path the xml case pins.
        r = start(0, "20131", log_format='')
        case("an empty log_format exports nothing", "LOG_FORMAT" not in r.procd,
             "procd params: %r" % (r.procd,))
        # 4d-bis. MAX_JSON_BODY_SIZE_MB is a first-class key the gateway
        # reads, and an out-of-range value is a boot failure: an operator
        # whose largest request bodies exceed the 10 MiB default had no
        # supported ceiling override on OpenWrt, because no env or .env
        # exists there. The bound is mirrored (1..1024, the gateway's own),
        # so a typo can never fail the boot: a usable value is exported, and
        # anything else exports nothing with a log line naming the value.
        r = start(0, "20131", max_json_body_mb='64')
        case("max_json_body_mb becomes MAX_JSON_BODY_SIZE_MB",
             "env MAX_JSON_BODY_SIZE_MB=64" in r.procd,
             "procd params: %r" % (r.procd,))
        for edge in ('1', '1024'):
            r = start(0, "20131", max_json_body_mb=edge)
            case("the bound's edge (%s) is exported" % edge,
                 ("env MAX_JSON_BODY_SIZE_MB=%s" % edge) in r.procd,
                 "procd params: %r" % (r.procd,))
        # 0 is the packaged default and means "the gateway's own ceiling",
        # so it is as silent as an absent option.
        r = start(0, "20131", max_json_body_mb='0')
        case("the default max_json_body_mb exports nothing",
             "MAX_JSON_BODY_SIZE_MB" not in r.procd
             and r.returncode == 0,
             "procd params: %r" % (r.procd,))
        # The three spellings that would fail the gateway's boot if they
        # reached it: a non-number, a zero, and a value above the ceiling.
        open(logger_file, "w").close()
        for bad in ('0', 'abc', '2000', '99999999999999999999', '1.5', ''):
            r = start(0, "20131", max_json_body_mb=bad)
            case("max_json_body_mb %r exports nothing" % (bad,),
                 "MAX_JSON_BODY_SIZE_MB" not in r.procd
                 and r.returncode == 0 and r.stderr.strip() == "",
                 "procd params: %r, exit %d, stderr %r"
                 % (r.procd, r.returncode, r.stderr[-200:]))
        # 9n. The upstream proxy trio reaches procd as HTTP_PROXY /
        # HTTPS_PROXY / ALL_PROXY, and the bypass list as NO_PROXY. The
        # gateway's net/http transport dials providers through
        # ProxyFromEnvironment, and syncEnvFromViper mirrors ALL_PROXY into
        # the two http(s) variables so the .env form and the OpenWrt form
        # agree (config.go). On a router there is no .env and no
        # environment file, so these UCI options are the only way to reach
        # a provider through a parent proxy, a tunnel or an
        # HTTPS-inspecting image — a box that needed one had no way to say
        # so at all. The value is a URL the transport dials, so the guard
        # is the scheme (http(s) or socks5) plus the length bound: a
        # scheme-less value or a non-proxy scheme exports nothing rather
        # than reaching the transport as a proxy it cannot dial. Empty (the
        # default) exports nothing and the gateway keeps talking direct.
        # Self-contained recorder, the same shape as the blocks above.

        def start_proxy(option, value):
            captured = os.path.join(tmp, "procd_proxy.log")
            open(captured, "w").close()
            injected = (
                "CFG_enabled=1\n"
                "CFG_port=20130\n"
                "CFG_host=''\n"
                "CFG_data_dir=" + sh_path(data_dir) + "\n"
                "CFG_auto_update=0\n"
                "CFG_jwt_secret=''\n"
                "CFG_log_level=info\n"
                "CFG_healthcheck=0\n"
                "CFG_open_lan=0\n"
                "CFG_" + option + "=" + shquote(value) + "\n"
            )
            recorder = ("procd_set_param() { printf '%s\\n' \"$*\" >> \""
                        + sh_path(captured) + "\"; }\n")
            path = os.path.join(tmp, "start_proxy.sh")
            write(path, prelude + recorder + injected + retarget(body)
                  + "\nstart_service\n")
            r = run([sh, path], env, cwd=tmp)
            r.procd = open(captured).read()
            return r

        proxy_vars = ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY")
        for value in ("http://lan:3128", "https://proxy.example.com:8080",
                      "socks5://127.0.0.1:1080"):
            r = start_proxy("upstream_proxy", value)
            case("upstream_proxy %s becomes %s" % (value, "/".join(proxy_vars)),
                 all(("env %s=%s" % (var, value)) in r.procd
                     for var in proxy_vars),
                 "procd params: %r" % (r.procd,))
            case("upstream_proxy %s does not abort start" % value,
                 r.returncode == 0 and r.stderr.strip() == "",
                 "exit %d, stderr %r" % (r.returncode, r.stderr[-200:]))
        r = start_proxy("upstream_proxy", "")
        case("an empty upstream_proxy exports nothing",
             not any(var in r.procd for var in proxy_vars)
             and r.returncode == 0 and r.stderr.strip() == "",
             "procd params: %r, exit %d, stderr %r"
             % (r.procd, r.returncode, r.stderr[-200:]))
        # The transport dials the value it is given, so a spelling it cannot
        # dial — a scheme-less one (the export leaves it to the caller to
        # prefix, which nothing here does), an FTP URL, an uppercase scheme
        # the transport does not recognise — exports nothing and keeps the
        # gateway talking direct instead of failing every upstream call.
        for bad in ("proxy.example.com:3128", "ftp://proxy.example.com",
                    "HTTP://lan:3128", "socks5h://127.0.0.1:1080",
                    "http://" + "a" * 600):
            r = start_proxy("upstream_proxy", bad)
            case("upstream_proxy %r exports nothing"
                 % bad[:40] + ("..." if len(bad) > 40 else ""),
                 not any(var in r.procd for var in proxy_vars)
                 and r.returncode == 0 and r.stderr.strip() == "",
                 "procd params: %r, exit %d, stderr %r"
                 % (r.procd, r.returncode, r.stderr[-200:]))
        # The bypass list is a host list, not a URL, so its guard is the
        # length bound alone: exported verbatim when it fits and refused
        # whole when it does not.
        r = start_proxy("upstream_no_proxy", "10.0.0.0/8,127.0.0.1,::1")
        case("upstream_no_proxy becomes NO_PROXY",
             "env NO_PROXY=10.0.0.0/8,127.0.0.1,::1" in r.procd,
             "procd params: %r" % (r.procd,))
        case("upstream_no_proxy does not abort start",
             r.returncode == 0 and r.stderr.strip() == "",
             "exit %d, stderr %r" % (r.returncode, r.stderr[-200:]))
        r = start_proxy("upstream_no_proxy", "")
        case("an empty upstream_no_proxy exports nothing",
             "NO_PROXY" not in r.procd
             and r.returncode == 0 and r.stderr.strip() == "",
             "procd params: %r, exit %d, stderr %r"
             % (r.procd, r.returncode, r.stderr[-200:]))
        r = start_proxy("upstream_no_proxy", "a" * 513)
        case("an upstream_no_proxy past 512 bytes exports nothing",
             "NO_PROXY" not in r.procd
             and r.returncode == 0 and r.stderr.strip() == "",
             "procd params: %r, exit %d, stderr %r"
             % (r.procd, r.returncode, r.stderr[-200:]))
        logged = (open(logger_file).read()
                  if os.path.exists(logger_file) else "")
        # 4d-ter. BASE_URL is the origin the gateway's SSO flows read: with
        # it unset, the oidc start and the saml acs flows refuse a request
        # that did not arrive over TLS, so an operator whose dashboard
        # origin is plain-LAN has no reachable SSO login. The option exports
        # only a non-empty http(s) origin carrying the host charset — a
        # pasted value with whitespace, a path or any other byte is refused
        # and logged instead of being handed to the gateway as a redirect
        # origin it cannot use.
        for good in ('http://192.168.1.10:20130', 'https://router.example.com',
                     'http://127.0.0.1', 'https://9router.lan'):
            r = start(0, "20131", base_url=good)
            case("a valid base_url (%s) becomes BASE_URL" % good,
                 ("env BASE_URL=%s" % good) in r.procd,
                 "procd params: %r" % (r.procd,))
        r = start(0, "20131", base_url='')
        case("an empty base_url exports nothing",
             "BASE_URL" not in r.procd and r.returncode == 0,
             "procd params: %r" % (r.procd,))
        open(logger_file, "w").close()
        for bad in ('http://192.168.1.1 ', ' http://192.168.1.1',
                    'http://192.168.1.1/dashboard', 'http://192.168.1.1/',
                    'http://', 'http://192.168.1.1;reboot', '192.168.1.1:20130',
                    'ftp://192.168.1.1', 'HTTPS://192.168.1.1'):
            r = start(0, "20131", base_url=bad)
            case("an invalid base_url (%r) exports nothing" % (bad,),
                 "BASE_URL" not in r.procd and r.returncode == 0
                 and r.stderr.strip() == "",
                 "procd params: %r, exit %d, stderr %r"
                 % (r.procd, r.returncode, r.stderr[-200:]))
        url_logged = (open(logger_file).read()
                  if os.path.exists(logger_file) else "")
        case("a refused max_json_body_mb is logged, naming the value",
             "2000" in logged and "abc" in logged
             and "is outside 1-1024" in logged
             and "is not a whole number of MiB" in logged,
             "logger: %r" % (logged,))
        case("the default max_json_body_mb is not logged",
             "max_json_body_mb '0'" not in logged
             and "max_json_body_mb 0 " not in logged,
             "logger: %r" % (logged,))
        case("a refused base_url is logged, naming the value",
             "192.168.1.1 " in url_logged
             and ("carries a byte an origin may not" in url_logged
                  or "is not an http(s) origin" in url_logged),
             "logger: %r" % (url_logged,))
        # 4d-quinquies. ANTHROPIC_BASE_URL and NINEROUTER_URL are the loopback
        # URLs the gateway writes into CLI-tool configs: it reads each one as a
        # plain string and only checks it is non-empty
        # (internal/handlers/media/clitools.go: os.Getenv("ANTHROPIC_BASE_URL")
        # / os.Getenv("NINEROUTER_URL")), and clientconfig writes the value into
        # the tool's own settings file, so a value that is not an http(s) URL is
        # a broken client config the operator cannot see from the router. The
        # options export only a non-empty http(s) URL carrying the URL charset,
        # with a magnitude bound: empty (the default) exports nothing and a
        # refused value is logged rather than handed to the gateway. The same
        # shape as the base_url block above, with a path allowed — the gateway
        # appends /v1 to the value it exports.
        cli_url_opts = (
            ("anthropic_base_url", "ANTHROPIC_BASE_URL"),
            ("ninerouter_url", "NINEROUTER_URL"),
        )
        for option, env_name in cli_url_opts:
            for good in ('http://127.0.0.1:20130', 'http://192.168.1.10:20130/v1',
                         'https://router.example.com', 'http://9router.lan/v1'):
                r = start(0, "20131", **{option: good})
                case("a valid %s (%s) becomes %s" % (option, good, env_name),
                     ("env %s=%s" % (env_name, good)) in r.procd,
                     "procd params: %r" % (r.procd,))
            r = start(0, "20131", **{option: ''})
            case("an empty %s exports nothing" % option,
                 env_name not in r.procd and r.returncode == 0,
                 "procd params: %r" % (r.procd,))
            open(logger_file, "w").close()
            for bad in ('192.168.1.1:20130', 'ftp://192.168.1.1', 'http://',
                        'http://192.168.1.1;reboot', 'http://192.168.1.1 x',
                        'http://' + 'a' * 300 + '.example.com',
                        'HTTP://192.168.1.1'):
                r = start(0, "20131", **{option: bad})
                case("an invalid %s (%r) exports nothing" % (option, bad[:40]),
                     env_name not in r.procd and r.returncode == 0
                     and r.stderr.strip() == "",
                     "procd params: %r, exit %d, stderr %r"
                     % (r.procd, r.returncode, r.stderr[-200:]))
            cli_logged = (open(logger_file).read()
                          if os.path.exists(logger_file) else "")
            case("a refused %s is logged, naming the value" % option,
                 "192.168.1.1:20130" in cli_logged
                 and "exporting nothing" in cli_logged,
                 "logger: %r" % (cli_logged,))
        # 4d-quater. DB_PATH is where the gateway keeps the database when the
        # operator wants it off flash: it resolves the database through
        # DATABASE_URL and then DB_PATH, with DATA_DIR/db/data.sqlite as the
        # default. Without the option an operator with a USB mount had to
        # hand-edit the wrapper, after which postinst's keep list still
        # archived /opt/9router/db — a path nothing wrote. Empty (the
        # default) exports nothing and the packaged layout stands.
        r = start(0, "20131", db_path='/mnt/sda1/9router/data.sqlite')
        case("db_path becomes DB_PATH",
             "env DB_PATH=/mnt/sda1/9router/data.sqlite" in r.procd,
             "procd params: %r" % (r.procd,))
        r = start(0, "20131", db_path='')
        case("an empty db_path exports nothing",
             "DB_PATH" not in r.procd and r.returncode == 0,
             "procd params: %r" % (r.procd,))
        case("db_path does not disturb DATA_DIR",
             "env DATA_DIR=" in r.procd,
             "procd params: %r" % (r.procd,))
        # 4e. TRUST_PROXY and TRUSTED_PROXIES are opt-in, and the default is
        # off. The gateway honours X-Forwarded-For / X-Real-IP only when one
        # of the two is present, and trusting those headers is what lets a
        # caller claim any client IP — so a config that never asked for proxy
        # trust must export nothing at all, exactly like host and jwt_secret.
        # TRUST_PROXY is exported as the string the gateway compares against
        # (`true`), because it parses the value rather than testing presence.
        r = start(0, "20131", trust_proxy=1)
        case("trust_proxy=1 becomes TRUST_PROXY", "env TRUST_PROXY=true" in r.procd,
             "procd params: %r" % (r.procd,))
        case("trust_proxy=1 alone exports no TRUSTED_PROXIES",
             "TRUSTED_PROXIES" not in r.procd, "procd params: %r" % (r.procd,))
        r = start(0, "20131", trust_proxy=0)
        case("trust_proxy=0 exports nothing",
             "TRUST_PROXY" not in r.procd and "TRUSTED_PROXIES" not in r.procd,
             "procd params: %r" % (r.procd,))
        case("trust_proxy=0 does not abort start", r.returncode == 0,
             "exit %d, stderr %r" % (r.returncode, r.stderr[-200:]))
        # '01' passes the character guard and the switch below reads it as 1:
        # a zero-padded spelling exported TRUST_PROXY=true. The read is an
        # exact '0'/'1' match now, so '01' takes the default (off).
        r = start(0, "20130", trust_proxy='01')
        case("a zero-padded trust_proxy exports nothing",
             "env TRUST_PROXY=true" not in r.procd,
             "procd params: %r" % (r.procd,))
        # A list is only honoured when it is set: the gateway reads
        # TRUSTED_PROXIES first and falls back to TRUST_PROXY, so an empty
        # list must not shadow it either.
        r = start(0, "20131", trusted_proxies='192.168.1.0/24,10.0.0.0/8')
        case("trusted_proxies becomes TRUSTED_PROXIES",
             "env TRUSTED_PROXIES=192.168.1.0/24,10.0.0.0/8" in r.procd,
             "procd params: %r" % (r.procd,))
        case("a CIDR list alone exports no TRUST_PROXY",
             "TRUST_PROXY" not in r.procd, "procd params: %r" % (r.procd,))
        r = start(0, "20131", trusted_proxies='')
        case("empty trusted_proxies exports nothing", "TRUSTED_PROXIES" not in r.procd,
             "procd params: %r" % (r.procd,))
        # Both options set: each reaches the environment and the gateway's own
        # precedence (the list wins) decides which ranges are trusted.
        r = start(0, "20131", trust_proxy=1, trusted_proxies='10.0.0.0/8')
        case("trust_proxy and a CIDR list both export",
             "env TRUST_PROXY=true" in r.procd
             and "env TRUSTED_PROXIES=10.0.0.0/8" in r.procd,
             "procd params: %r" % (r.procd,))
        # 4e-bis. the export is now guarded per entry. The gateway's
        # ParseCIDRList skips an entry it cannot parse instead of failing, so
        # a hand-edited trusted_proxies was exported verbatim and the gateway
        # trusted only the parseable ranges: with trust_proxy on, the range
        # the operator added the option for was silently untrusted and
        # nothing anywhere said so. Every other export in the file is
        # guarded; this one now is too.
        open(logger_file, "w").close()
        r = start(0, "20131", trusted_proxies='192.168.1.0/33')
        case("an entry the gateway cannot parse is not exported",
             "TRUSTED_PROXIES" not in r.procd and r.returncode == 0,
             "procd params: %r" % (r.procd,))
        case("the refused entry is named in the log",
             "192.168.1.0/33" in (open(logger_file).read()
                                  if os.path.exists(logger_file) else ""),
             "logger: %r" % (open(logger_file).read()
                             if os.path.exists(logger_file) else None,))
        case("the refusal does not abort start", r.returncode == 0,
             "exit %d, stderr %r" % (r.returncode, r.stderr[-200:]))
        # One bad entry refuses the whole list: exporting the good half is
        # what made a half-trusted list read as a fully trusted one.
        r = start(0, "20131", trusted_proxies='10.0.0.0/8,192.168.1.0/33')
        case("one bad entry refuses the whole list",
             "TRUSTED_PROXIES" not in r.procd,
             "procd params: %r" % (r.procd,))
        case("the export of a refused list does not shadow trust_proxy",
             "env TRUST_PROXY" not in r.procd,
             "procd params: %r" % (r.procd,))
        # The spellings the docs promise still export: an IPv4 CIDR, a bare
        # address (read as /32 or /128), an IPv6 CIDR, the RFC 4291 trailing
        # dotted quad, and the space after the comma the LuCI page writes
        # (ParseCIDRList trims each entry, so the guard has to agree).
        for good in ('192.168.1.0/24', '10.0.0.1', '2001:db8::/32', '::1',
                     '2001:db8::192.168.1.1/64', 'fd00::/8', '::',
                     '0.0.0.0/0', '10.0.0.0/8, fd00::/8',
                     ' 10.0.0.0/8 , fd00::/8 '):
            r = start(0, "20131", trusted_proxies=good)
            case("a valid trusted_proxies list (%s) still exports" % good,
                 ("env TRUSTED_PROXIES=%s" % good) in r.procd,
                 "procd params: %r" % (r.procd,))
        # The spellings netip refuses, and therefore the gateway skips: an
        # out-of-range mask, an octet with a leading zero, a MAC, a
        # truncated IPv6 literal, a zone id, an empty or leading-zero mask,
        # a scheme, and a list that is only commas.
        for bad in ('192.168.1.0/33', '192.168.001.1/24', '192.168.1.999',
                    '2001:db8:::1', '2001:db8::/129', 'aa:bb:cc:dd:ee:ff',
                    'fe80:12:34', 'fe80::1%eth0', '192.168.1.0/',
                    '192.168.1.0/024', '10.0.0.0/8, 192.168.1.0/33',
                    'http://10.0.0.1', ' , ', '192.168.1.0 /24'):
            r = start(0, "20131", trusted_proxies=bad)
            case("an invalid trusted_proxies list (%r) exports nothing" % (bad,),
                 "TRUSTED_PROXIES" not in r.procd and r.returncode == 0
                 and r.stderr.strip() == "",
                 "procd params: %r, exit %d, stderr %r"
                 % (r.procd, r.returncode, r.stderr[-200:]))
        # TRUST_CLOUDFLARE is a third switch the gateway reads on its own: an
        # operator terminating at Cloudflare has no other way to set it, and a
        # package that never exported it made the gateway's own support
        # unreachable. Same shape as the other two — off by default, exported
        # as the string the gateway compares against.
        r = start(0, "20131", trust_cloudflare='1')
        case("trust_cloudflare=1 becomes TRUST_CLOUDFLARE",
             "env TRUST_CLOUDFLARE=true" in r.procd,
             "procd params: %r" % (r.procd,))
        r = start(0, "20131", trust_cloudflare='0')
        case("trust_cloudflare=0 exports nothing",
             "TRUST_CLOUDFLARE" not in r.procd,
             "procd params: %r" % (r.procd,))
        case("trust_cloudflare=0 does not abort start", r.returncode == 0,
             "exit %d, stderr %r" % (r.returncode, r.stderr[-200:]))
        # The two environment secrets the gateway reads with hardcoded
        # fallbacks. postinst fills each once, and the init exports one only
        # when the option is set — an empty option must export nothing, so the
        # gateway's own default is what a deliberately blanked value means.
        r = start(0, "20131", api_key_secret='gen-key-material')
        case("api_key_secret becomes API_KEY_SECRET",
             "env API_KEY_SECRET=gen-key-material" in r.procd,
             "procd params: %r" % (r.procd,))
        r = start(0, "20131", machine_id_salt='gen-salt-material')
        case("machine_id_salt becomes MACHINE_ID_SALT",
             "env MACHINE_ID_SALT=gen-salt-material" in r.procd,
             "procd params: %r" % (r.procd,))
        r = start(0, "20131", api_key_secret='')
        case("empty api_key_secret exports nothing",
             "API_KEY_SECRET" not in r.procd and "MACHINE_ID_SALT" not in r.procd,
             "procd params: %r" % (r.procd,))
        case("empty api_key_secret does not abort start", r.returncode == 0,

             "exit %d, stderr %r" % (r.returncode, r.stderr[-200:]))
        # 4e. AUTO_UPDATE_INTERVAL_HOURS is the operator-set check cadence,
        # and its default is the gateway's own interval. The gateway parses
        # the value with a plain integer parse and applies that default when
        # the value is absent, zero or not a number, so the same numeric
        # guard as mem_limit/nofile_limit keeps an operator typo out of the
        # environment: a zero, empty or malformed option exports nothing, and
        # 0 means "the gateway's own interval" rather than no interval at all.
        # The interval only rides along with auto_update=1 on a router, but
        # the export is independent of it, so the case below pins the value
        # rather than the switch.
        r = start(0, "20131", auto_update_interval_hours='24')
        case("auto_update_interval_hours becomes AUTO_UPDATE_INTERVAL_HOURS",
             "env AUTO_UPDATE_INTERVAL_HOURS=24" in r.procd,
             "procd params: %r" % (r.procd,))
        case("the interval leaves AUTO_UPDATE to its own option",
             "env AUTO_UPDATE=false" in r.procd,
             "procd params: %r" % (r.procd,))
        # Zero is the packaged default and the gateway's own fallback, so it
        # must not be exported as a variable that would then be ignored.
        r = start(0, "20131", auto_update_interval_hours='0')
        case("zero interval exports nothing",
             "AUTO_UPDATE_INTERVAL_HOURS" not in r.procd,
             "procd params: %r" % (r.procd,))
        # An empty option is a present-but-empty value, which the config stub
        # does express: `config_get` then returns empty and the numeric guard
        # turns it into 0, so nothing is exported.
        r = start(0, "20131", auto_update_interval_hours='')
        case("empty interval exports nothing",
             "AUTO_UPDATE_INTERVAL_HOURS" not in r.procd,
             "procd params: %r" % (r.procd,))
        r = start(0, "20131", auto_update_interval_hours='daily')
        case("malformed interval exports nothing",
             "AUTO_UPDATE_INTERVAL_HOURS" not in r.procd,
             "procd params: %r" % (r.procd,))
        r = start(0, "20131", auto_update_interval_hours='1.5')
        case("a fractional interval exports nothing",
             "AUTO_UPDATE_INTERVAL_HOURS" not in r.procd,
             "procd params: %r" % (r.procd,))
        case("malformed interval does not abort start", r.returncode == 0,
             "exit %d, stderr %r" % (r.returncode, r.stderr[-200:]))
        # 4f. the magnitude bound the export test needs. `[` answers a value
        # it cannot parse with an error instead of an answer, so a 20-digit
        # option — a stuck key in the form — makes the `-gt 0` test below it
        # fail without answering: every start prints the shell's own error
        # into the boot log and the option then silently does nothing, while
        # the page keeps showing the interval the operator typed. Every other
        # numeric read the service makes (port, mem_limit, nofile_limit) and
        # every one the probe makes (healthcheck_threshold, timeout, backoff)
        # bounds the magnitude first, for exactly this reason. Five digits is
        # already eleven years of checking, so the length test both guards the
        # parse and settles the range, and an unusable value falls back to the
        # option's own default: 0, the gateway's own interval.
        r = start(0, "20131", auto_update_interval_hours="99999999999999999999")
        case("an oversized interval exports nothing",
             "AUTO_UPDATE_INTERVAL_HOURS" not in r.procd,
             "procd params: %r" % (r.procd,))
        case("an oversized interval does not abort start", r.returncode == 0,
             "exit %d, stderr %r" % (r.returncode, r.stderr[-200:]))
        case("an oversized interval leaves stderr clean", r.stderr.strip() == "",
             "stderr: %r" % (r.stderr[-300:],))

        # 4b'. the three booleans that decide what the service does, read with a
        # present-but-empty option: a LuCI form that never wrote the select, and
        # a hand-edited `option enabled ''`, both answer empty instead of the
        # init script's default. Every switch below is arithmetic (`-ne 1`,
        # `-eq 1`), and an empty operand is an error in ash ("out of range")
        # that takes the branch — which starts a service whose switch is off
        # and drops the probe cron entry whose default is on. Each read is now
        # guarded by a case that maps anything that is not 0 or 1 to the
        # option's own default, so an absent option and an empty one answer
        # identically. stderr is asserted clean because the arithmetic error
        # is the tell: the branch a failing test takes is not the only damage.
        r = start(0, "20131", enabled='')
        case("an empty enabled still starts the service",
             "env PORT=20131" in r.procd and r.returncode == 0,
             "procd params: %r, exit %d, stderr %r" % (
                 r.procd, r.returncode, r.stderr[-200:]))
        r = start(0, "20131", auto_update='')
        case("an empty auto_update leaves AUTO_UPDATE off",
             "env AUTO_UPDATE=false" in r.procd,
             "procd params: %r" % (r.procd,))
        start(0, "20131", healthcheck='0')
        r = start(0, "20131", healthcheck='')
        table = os.path.join(crontab_dir, "root")
        case("an empty healthcheck still installs the probe line",
             "9router-go-healthcheck" in (text_of(table) or ""),
             "crontab: %r" % (text_of(table),))
        for label, res in (("enabled", start(0, "20131", enabled='')),
                           ("auto_update", start(0, "20131", auto_update='')),
                           ("healthcheck", start(0, "20131", healthcheck=''))):
            case("an empty %s does not make the shell complain" % label,
                 res.stderr.strip() == "",
                 "stderr: %r" % res.stderr[-200:])

        # The character guard passes the zero-padded spellings through, and the
        # arithmetic tests then read '00' as 0 and '01' as 1: a config carrying
        # `option enabled '00'` stopped a service whose default is on. Each
        # boolean read is now an exact '0'/'1' match - only those two spellings
        # keep their values, every other one takes the option's default.
        r = start(0, "20131", enabled='00')
        case("a zero-padded enabled still starts the service",
             "env PORT=20131" in r.procd and r.stderr.strip() == "",
             "procd params: %r, stderr %r" % (r.procd, r.stderr[-200:]))

        # 4b'''. the two booleans that only gate an export and a firewall rule
        # were read straight into `[ ... -eq 1 ]` with no guard at all, while
        # docs/OPENWrt.md ("Service control") promises every boolean option —
        # and it names open_lan and trust_proxy there — "reads as its default
        # when it is absent or empty ... and never an error". The three that
        # decide what the service does got exactly this case guard when that
        # promise was first broken; these two were left out, so an empty
        # option (a LuCI form that never wrote the select, a hand-edited
        # `option open_lan ''`) answers ash's arithmetic error instead of the
        # default. The branch still lands where the default puts it, but every
        # start writes `[: bad number` into logread over a config that reads
        # fine, and the same error swallows the `true` spelling an operator
        # copies from the gateway's own TRUST_PROXY=true.
        r = start(1, "20130")
        n = rules_named(db, "9router-go-allow-lan")
        case("open_lan=1 installs the rule the empty case is measured against",
             n == 1, "found %d rules" % n)
        r = start('', "20130")
        case("an empty open_lan leaves the rule in its default state",
             rules_named(db, "9router-go-allow-lan") == 0
             and r.returncode == 0,
             "rules: %d, exit %d" % (rules_named(db, "9router-go-allow-lan"),
                                     r.returncode))
        case("an empty open_lan does not make the shell complain",
             r.stderr.strip() == "",
             "stderr: %r" % r.stderr[-200:])
        r = start(0, "20130", trust_proxy='1')
        case("trust_proxy=1 still exports TRUST_PROXY",
             "env TRUST_PROXY=true" in r.procd,
             "procd params: %r" % (r.procd,))
        for spelling in ('', 'true'):
            r = start(0, "20130", trust_proxy=spelling)
            case("trust_proxy %r takes its default without a shell complaint"
                 % (spelling,),
                 "TRUST_PROXY" not in r.procd and r.returncode == 0
                 and r.stderr.strip() == "",
                 "procd params: %r, exit %d, stderr %r"
                 % (r.procd, r.returncode, r.stderr[-200:]))

        # 4g. data_dir is the one option the init script reads into a path
        # with no guard at all, and it is the only one whose unguarded read
        # touches the filesystem: `mkdir -p "$data_dir/db"` runs it as given,
        # so an empty option (a LuCI form that never wrote it, a hand-edited
        # `option data_dir ''`) makes the service mkdir "/db" at the
        # filesystem root — refused on a read-only image, and created on a
        # writable overlay with the gateway's database landing in a directory
        # nothing else in the package (postinst, prerm, the backup helper and
        # the launcher) agrees is the data dir. Every one of those four maps
        # an empty or absent value to /opt/9router; the service is the one
        # reader that did not, so the exported DATA_DIR and the log line went
        # out empty while the keep list archived /opt/9router/db.
        r = start(0, "20130", data_dir='', retarget_default_dir=True)
        case("an empty data_dir still starts on the default directory",
             "env DATA_DIR=%s" % sh_path(default_data_dir) in r.procd
             and r.returncode == 0,
             "procd params: %r, exit %d, stderr %r" % (
                 r.procd, r.returncode, r.stderr[-200:]))
        # The sandbox fact, not the host: `not os.path.isdir("/db")` looked at
        # the machine running the suite — a host that happens to have a /db
        # failed this case for no reason, and a root run of a genuinely
        # regressed script created one there. The retargeted default resolving
        # plus no db beside the sandbox root is what the case claims here.
        case("an empty data_dir does not mkdir the filesystem root",
             os.path.isdir(default_data_dir)
             and not os.path.isdir(os.path.join(tmp, "db"))
             and r.returncode == 0,
             "default %s resolves: %s, %s exists: %s, exit %d"
             % (default_data_dir, os.path.isdir(default_data_dir),
                os.path.join(tmp, "db"),
                os.path.isdir(os.path.join(tmp, "db")), r.returncode))
        case("an empty data_dir does not make the shell complain",
             r.stderr.strip() == "",
             "stderr: %r" % (r.stderr[-200:],))

        # 4e. the port must be one the gateway can bind. procd's respawn turns
        # an unbindable port into a restart loop whose only trace is a logd
        # line nobody reads, and the health check already clamps its own copy
        # of the option for the probe URL — so the service clamps the same
        # way and the two can never disagree.
        r = start(0, "99999")
        case("an out-of-range port falls back to 20130", "env PORT=20130" in r.procd,
             "procd params: %r" % (r.procd,))
        r = start(0, "0")
        case("port zero falls back to 20130", "env PORT=20130" in r.procd,
             "procd params: %r" % (r.procd,))
        r = start(0, "not-a-port")
        case("a non-numeric port falls back to 20130", "env PORT=20130" in r.procd,
             "procd params: %r" % (r.procd,))
        case("the port fallback does not abort start", r.returncode == 0,
             "exit %d, stderr %r" % (r.returncode, r.stderr[-200:]))
        # 4f. the host is the same failure one option down: a value the gateway
        # cannot bind exits it on start, and procd restarts every 5 seconds for
        # an hour with nothing in the log but a line nobody reads. The health
        # check probes the same option, so the service clamps it too — and an
        # IPv6 literal is a bind address, not a host:port pair, so the guard
        # has to let '::' and '2001:db8::1' through. A host:port pair whose
        # host part is hex-only ('abcd:20130') is still a host:port pair — the
        # documented non-bindable spelling — and the old rule read it as an
        # IPv6 literal because every character was a hex digit. The same rule
        # also accepted spellings that are neither an address nor a pair: a
        # MAC's six hex groups ('aa:bb:cc:dd:ee:ff') and a truncated address
        # ('fe80:12:34') carry two colons or more, so "two colons is an IPv6
        # literal" exported them as HOST, the gateway could not bind either,
        # and procd respawned it every 5 seconds for an hour — the exact loop
        # the clamp exists to prevent.
        for bad in ("localhost:20130", "http://192.168.1.10", "192.168.1.10 ",
                    "not a host", "/opt/9router", "abcd:20130",
                    "aa:bb:cc:dd:ee:ff", "fe80:12:34", ":::", "12345:1:2"):
            r = start(0, "20130", host=bad)
            case("an un-bindable host (%r) exports no HOST" % bad.strip(),
                 "env HOST=" not in r.procd and r.returncode == 0,
                 "procd params: %r" % (r.procd,))
        # 4f-3. the charset test was a reject-list of four characters (a
        # space, a tab, '/', '='), and every other byte Go's net reads as a
        # non-host sailed through it: a pasted 'user@192.168.1.1', a stray
        # '192.168.1.1;reboot', a glob 'host*', a trailing '~', a brace, a
        # comma-separated pair. netip.ParseAddr refuses every one of them and
        # net.Listen fails the lookup, so each was exported as HOST and the
        # gateway died on start — the respawn loop the clamp exists to
        # prevent, taken on a value that is neither an address nor a
        # hostname. The charset now names what a bind address may carry
        # (letters, digits, '.', '-', and ':' for IPv6) and refuses the rest,
        # the way netip reads a value the runtime binds.
        for bad in ("192.168.1.1;reboot", "user@192.168.1.1",
                    "192.168.1.1,10.0.0.1", "192.168.1.1#x", "host*",
                    "a'b", "192.168.1.1~", "{a}"):
            r = start(0, "20130", host=bad)
            case("an un-bindable host (%r) exports no HOST" % bad.strip(),
                 "env HOST=" not in r.procd and r.returncode == 0,
                 "procd params: %r" % (r.procd,))
        for good in ("::", "2001:db8::1", "192.168.1.10", "gateway.lan",
                     "2001:db8:0:0:0:0:0:1", "1::", "my-router"):
            r = start(0, "20130", host=good)
            case("a bindable host (%s) still exports HOST" % good,
                 ("env HOST=%s" % good) in r.procd,
                 "procd params: %r" % (r.procd,))
        # 4f-4. an underscore hostname is a legal DNS label the runtime
        # resolves, but the charset test refuses every byte outside the
        # address/hostname set, so the value was dropped — and the bind fell
        # back to every interface, the opposite of the LAN-restricted bind
        # the operator configured, with no log line separating a refused
        # legal hostname from a value no parser would read. The refusal now
        # has its own line naming the fallback.
        open(logger_file, "w").close()
        for legal in ("my_router", "router_1", "a_b.c-d"):
            r = start(0, "20130", host=legal)
            case("an underscore host (%r) exports no HOST" % legal,
                 "env HOST=" not in r.procd and r.returncode == 0,
                 "procd params: %r" % (r.procd,))
        host_logged = (open(logger_file).read()
                       if os.path.exists(logger_file) else "")
        case("a charset-refused host is logged distinctly, naming the fallback",
             "refused by the charset test" in host_logged
             and "my_router" in host_logged
             and "all interfaces" in host_logged,
             "logger: %r" % (host_logged,))
        # 4f-2. RFC 4291's alternative spelling of an address's low 32 bits:
        # '::ffff:192.168.1.1', '2001:db8::192.168.1.1'. Go's netip parses
        # every one of them (netip.ParseAddr) and Go's listener binds the
        # IPv4-mapped form to the IPv4 address itself - net.Listen("tcp",
        # "[::ffff:127.0.0.1]:0") listens on 127.0.0.1 and answers there.
        # The guard judged a colon-spelled value with a hex-only charset
        # test first, and a dot is not a hex digit, so these spellings
        # failed the charset and the bind silently fell back to all
        # interfaces: the operator who narrowed the dashboard to one
        # address got it on every interface. The same matcher the LuCI
        # trusted_proxies guard uses (expand the quad to the two hex groups
        # it stands for, then judge both spellings with one test set) is
        # what keeps the bind deliberate.
        for good in ("::ffff:192.168.1.1", "::FFFF:192.168.1.1",
                     "2001:db8::192.168.1.1", "1:2:3:4:5:6:192.168.1.1",
                     "::192.168.1.1", "64:ff9b::10.0.0.1"):
            r = start(0, "20130", host=good)
            case("a dotted-quad IPv6 host (%s) still exports HOST" % good,
                 ("env HOST=%s" % good) in r.procd,
                 "procd params: %r" % (r.procd,))
        # The spellings netip refuses must still fall back: an octet with a
        # leading zero ('001') or above 255, a quad that is not the
        # address's final fields ('1:2:3:4:5:6:7:192.168.1.1' expands to
        # nine groups), a zone id, and a quad that is not four fields.
        for bad in ("::ffff:192.168.001.1", "::ffff:999.1.1.1",
                    "1:2:3:4:5:6:7:192.168.1.1", "fe80::192.168.1.1%eth0",
                    "::ffff:192.168.1.1.5", "192.168.1.1.5:80"):
            r = start(0, "20130", host=bad)
            case("an un-bindable dotted-quad host (%r) exports no HOST" % bad.strip(),
                 "env HOST=" not in r.procd and r.returncode == 0,
                 "procd params: %r" % (r.procd,))
        # 4f-4. a colon-free value the runtime reads as an address only when
        # it is a canonical dotted quad: four fields, each 0-255 with no
        # leading zero. Go's netip refuses every other digits-and-dots
        # spelling - an octet with a leading zero ('192.168.001.1'), one
        # above 255 ('192.168.1.999'), a quad that is not four fields
        # ('1.2.3.4.5', '192.168.1.1.5'), an empty field at either end
        # ('192.168.1.', '.192.168.1') - and net.Listen then fails the
        # lookup, so each exported HOST kills the gateway on start and
        # procd respawns it every 5 seconds for an hour. The charset test
        # above lets all of them through: every byte is a digit or a dot.
        for bad in ("192.168.001.1", "192.168.01.1", "192.168.1.999",
                    "1.2.3.4.5", "192.168.1.1.5", "192.168.1.",
                    ".192.168.1", "192.168.1.9999"):
            r = start(0, "20130", host=bad)
            case("an un-bindable IPv4 host (%r) exports no HOST" % bad.strip(),
                 "env HOST=" not in r.procd and r.returncode == 0,
                 "procd params: %r" % (r.procd,))
        # the canonical quads still export: the guard must not eat the
        # addresses it exists to keep.
        for good in ("192.168.1.10", "10.0.0.1", "127.0.0.1",
                     "0.0.0.0", "255.255.255.255"):
            r = start(0, "20130", host=good)
            case("a bindable IPv4 host (%s) still exports HOST" % good,
                 ("env HOST=%s" % good) in r.procd,
                 "procd params: %r" % (r.procd,))
        r = start(0, "65535")
        case("the port ceiling passes through unchanged", "env PORT=65535" in r.procd,
             "procd params: %r" % (r.procd,))
        r = start(0, "20131")
        case("a valid port passes through unchanged", "env PORT=20131" in r.procd,
             "procd params: %r" % (r.procd,))
        # 4g. a numeric port too long for the shell: `[` parses its operands as
        # integers, so a 20-digit option makes the range test fail with "out of
        # range" instead of answering - the clamp never runs and the unbindable
        # value is exported, which is the respawn loop the clamp exists to
        # prevent. mem_limit and nofile_limit bound their magnitude first; the
        # port read did not. stderr is asserted clean because the arithmetic
        # error is the tell.
        r = start(0, "99999999999999999999")
        case("an oversized port falls back to 20130", "env PORT=20130" in r.procd,
             "procd params: %r" % (r.procd,))
        case("the oversized port fallback does not abort start", r.returncode == 0,
             "exit %d, stderr %r" % (r.returncode, r.stderr[-200:]))
        r = start(0, "99999999999999999999")
        case("an oversized port leaves stderr clean", r.stderr.strip() == "",
             "stderr: %r" % (r.stderr[-200:],))

        # 4h. the firewall rule carries the clamped port, not the raw value: an
        # oversized dest_port is a rule uci accepts and the kernel rejects.
        start(1, "99999999999999999999")
        case("an oversized port writes the default into the firewall rule",
             ports_named(db, "9router-go-allow-lan") == ["20130"],
             "ports: %r" % (ports_named(db, "9router-go-allow-lan"),))

        # 4i. the pid file is the one liveness signal the LuCI page and the
        # backup helper share, and a stale or reused pid in it makes each
        # answer `kill -0` with "running" while the gateway is dead. The
        # launcher writes the file on every start but nothing removed it, so a
        # crash, a reboot or a stop left the previous pid behind. start_service
        # now truncates the file before the instance is spawned, and
        # stop_service removes it: after a stop the path must not report
        # running.
        pidfile = os.path.join(varun_dir, "9router-go.pid")

        def stop(open_lan=0, port="20131", pid_before=None):
            if pid_before is not None:
                write(pidfile, "%d\n" % pid_before, 0o644)
            path = os.path.join(tmp, "stop.sh")
            write(path, prelude + _injected(port, open_lan) + retarget(body)
                  + "\nstop_service\n")
            return run([sh, path], env, cwd=tmp)

        # A pid that exists (this harness process) is the stale/reused case:
        # kill -0 on it answers success, which is the false "running" the
        # readers reported.
        r = stop(pid_before=os.getpid())
        pidtext = open(pidfile).read() if os.path.exists(pidfile) else None
        case("stop_service removes the pid file", not os.path.exists(pidfile),
             "pidfile still present: %r" % (pidtext,))
        case("stop_service exits 0", r.returncode == 0,
             "exit %d, stderr %r" % (r.returncode, r.stderr[-200:]))
        write(pidfile, "%d\n" % os.getpid(), 0o644)
        r = start(0, "20131")
        pidtext = open(pidfile).read() if os.path.exists(pidfile) else None
        case("start_service truncates a stale pid before spawn",
             pidtext == "", "pidfile: %r" % (pidtext,))
        case("start_service still exports the pid file to the launcher",
             "env NINE_ROUTER_PIDFILE=" in r.procd and r.returncode == 0,
             "procd params: %r, exit %d" % (r.procd, r.returncode))

        # 5. the probe survives a config that predates every option
        hc = retarget(open(os.path.join(src, "9router-go-healthcheck")).read())
        run_dir = os.path.join(tmp, "run")
        os.makedirs(run_dir, exist_ok=True)
        hc = re.sub(r"RUN_DIR=.*", lambda m: "RUN_DIR=" + sh_path(run_dir), hc)
        hc_path = os.path.join(tmp, "healthcheck.sh")
        write(hc_path, hc)

        env2 = dict(env)
        env2["UCI_DB"] = empty
        write(running_flag, "1\n", 0o644)
        r = run([sh, hc_path], env2)
        case("healthcheck exits 0 on a config without options", r.returncode == 0,
             "exit %d, stderr %r" % (r.returncode, r.stderr[-200:]))

        # 6. a failed probe increments the counter
        counter = os.path.join(run_dir, "9router-go-healthcheck.failures")
        if os.path.exists(counter):
            os.remove(counter)
        write(status, "1\n", 0o644)
        run([sh, hc_path], env2)
        got = open(counter).read().strip() if os.path.exists(counter) else None
        case("a failed probe increments the counter", got == "1", "counter: %r" % (got,))

        # 7. a healthy probe clears the counter
        write(status, "0\n", 0o644)
        run([sh, hc_path], env2)
        case("a healthy probe clears the counter", not os.path.exists(counter),
             "counter file still present")
        # 6a. the failure line names what was probed. It used to name only
        # the port, which reads the same either way after the host guard
        # rewrote an unbindable host to 127.0.0.1 — the one case where the
        # operator needs to see the fallback firing — and on a non-default
        # bind it could not say which address failed at all: the difference
        # between the gateway being wedged and the probe aiming at the
        # wrong address. The logger stub records the line, so the case
        # asserts the URL it carries for both spellings.
        def logged(host):
            open(logger_file, "w").close()
            e = dict(env2)
            e["UCI_HOST"] = host
            write(status, "1\n", 0o644)
            run([sh, hc_path], e)
            return open(logger_file).read()

        out = logged("fe80::1%eth0")
        case("the failure line names the URL the fallback probe hit",
             "health check failed" in out
             and "http://127.0.0.1:20130/health" in out,
             "log: %r" % (out,))
        out = logged("fe80::1")
        case("the failure line carries the bracketed IPv6 URL",
             "http://[fe80::1]:20130/health" in out,
             "log: %r" % (out,))
        # 7g. a present-but-empty `enabled` read is the option's default (on),
        # not a stop. The init script maps anything that is not 0 or 1 to the
        # default (openwrt/9router-go.init guards this read the same way), so a
        # config carrying `option enabled ''` still starts the gateway — and the
        # watchdog then has to probe it. The healthcheck's compare is an exact
        # string test (`[ "$enabled" = "1" ] || exit 0`), so an empty read exits
        # early and the once-a-minute probe goes silent on a box whose service
        # runs: wedged-listener protection disappears with no message anywhere.
        # A LuCI form that never wrote the select, and a hand-edited empty
        # option, both land on this path.
        write(empty, "main.enabled=\n", 0o644)
        write(status, "1\n", 0o644)
        if os.path.exists(counter):
            os.remove(counter)
        r = run([sh, hc_path], env2)
        got = open(counter).read().strip() if os.path.exists(counter) else None
        case("an empty enabled still probes",
             r.returncode == 0 and got == "1",
             "exit %d, counter: %r — the probe stopped on a running service"
             % (r.returncode, got))
        case("an empty enabled does not print a shell error",
             r.stderr.strip() == "", "stderr: %r" % (r.stderr[-200:],))
        write(empty, "", 0o644)
        # 7a. the init script owns the health-check cron entry.
        # postinst and prerm used to rewrite /etc/crontabs/root themselves, so
        # the same job existed three times with different idempotency: the
        # copies rewrote the file and restarted cron on every install, while
        # cron_sync compared first and skipped the flash write. They now call
        # `sync_cron <0|1>` here, which only works if the command is declared
        # (rc.common drops an unknown action to `help`) — so both the surface
        # and the behaviour are asserted.
        crontab = os.path.join(crontab_dir, "root")
        # An operator job that *mentions* this package's helpers must survive:
        # removal matched the helper's path as a substring, so a verify run or
        # a pipe to logger that named 9router-go-backup was deleted with our
        # entry, silently, on the next install.
        write(crontab,
              "*/5 * * * * /usr/bin/operator-job\n"
              "0 4 * * * /usr/bin/9router-go-backup --verify\n"
              "*/2 * * * * /usr/bin/9router-go-healthcheck | logger -t probe\n",
              0o644)

        def cron_lines():
            # The entries this package owns are the tagged ones; operator lines
            # may name the same helper, so the helper path is not a handle.
            return [l.strip() for l in open(crontab) if " # 9router-go:" in l]

        def owned(tag):
            return [l for l in cron_lines() if "# 9router-go:" + tag in l]
        def init_command(action, *args):
            # Dispatch the way rc.common does, not by calling the function
            # directly: rc.common sets `initscript=$1; action=$2; shift 2`,
            # then calls `$action "$@"`, so the command name is shifted away
            # and the requested state lands in $1. The dummy initscript name
            # and the shift reproduce that here; without them a `sync_cron`
            # that reads `$2` would see the state and pass for the wrong
            # reason, which is exactly the bug this case exists to catch.
            path = os.path.join(tmp, "cmd.sh")
            write(path, prelude + _injected("20130", 1) + retarget(body)
                  + '\ninitscript="$1"\naction="$2"\nshift 2\n"$action" "$@"\n')
            return run([sh, path, "9router-go", action] + list(args), env, cwd=tmp)

        init_command("sync_cron", "1")
        lines = owned("healthcheck")
        case("sync_cron 1 installs exactly one probe line", len(lines) == 1,
             "lines: %r" % (lines,))
        init_command("sync_cron", "1")
        lines = owned("healthcheck")
        case("sync_cron 1 is idempotent", len(lines) == 1, "lines: %r" % (lines,))
        case("sync_cron keeps the operator's own cron jobs",
             "operator-job" in (text_of(crontab) or ""), "operator job lost")
        table = text_of(crontab) or ""
        case("sync_cron keeps an operator line that only mentions a helper",
             "9router-go-backup --verify" in table
             and "9router-go-healthcheck | logger" in table,
             "operator job naming a helper was deleted:\n%s" % table)
        case("sync_cron tags the entry it owns",
             "9router-go:healthcheck" in table, "no owner tag:\n%s" % table)
        # The boot path is what a router actually takes: start_service, not an
        # operator typing the verb. It called two functions that did not exist
        # (cron_sync, and backup_cron_sync with the values instead of the
        # state), so every boot reconciled nothing - a healthcheck=0 box kept
        # its probe cron line forever and a backup schedule change never
        # reached /etc/crontabs/root until the next opkg install.
        def cron_lines():
            # The entries this package owns are the tagged ones; operator lines
            # may name the same helper, so the helper path is not a handle.
            return [l.strip() for l in open(crontab) if " # 9router-go:" in l]

        def owned(tag):
            return [l for l in cron_lines() if "# 9router-go:" + tag in l]

        start(0, "20130", healthcheck='0')
        case("start_service removes the probe line when healthcheck is off",
             not owned("healthcheck"), "lines: %r" % (cron_lines(),))
        start(0, "20130", healthcheck='1')
        probe = owned("healthcheck")
        case("start_service installs exactly one probe line",
             len(probe) == 1, "lines: %r" % (cron_lines(),))
        start(0, "20130", healthcheck='1')
        case("start_service reconciles the probe line idempotently",
             len(owned("healthcheck")) == 1, "lines: %r" % (cron_lines(),))
        # '00' passes the character guard and the switch below reads it as
        # arithmetic off, dropping the probe line the option's default keeps.
        # The read is exact now, so '00' takes the default (on) the way '' does.
        start(0, "20130", healthcheck='00')
        case("a zero-padded healthcheck still installs the probe line",
             len(owned("healthcheck")) == 1, "lines: %r" % (cron_lines(),))
        # The backup owner: the shipped call passed the values to a function
        # that does not exist, so a schedule change never reached cron at boot.
        start(0, "20130", backup_schedule='daily', backup_time='04:15')
        backup = owned("backup")
        case("start_service installs the backup line for a daily schedule",
             backup == ["15 4 * * * /usr/bin/9router-go-backup scheduled # 9router-go:backup"],
             "lines: %r" % (backup,))
        # off means off, through the same boot path
        start(0, "20130", backup_schedule='off')
        case("start_service removes the backup line for schedule=off",
             not any("9router-go-backup" in l for l in cron_lines()),
             "lines: %r" % (cron_lines(),))
        installed = len(owned("healthcheck"))
        init_command("sync_cron", "0")
        case("sync_cron 0 removes the probe line",
             installed == 1 and not owned("healthcheck"),
             "installed=%d, remaining=%r" % (installed, cron_lines()))
        # Removal drops *our* entry, tagged, and nothing else: the exact
        # legacy line and any operator line naming a helper stay.
        case("sync_cron 0 leaves every operator line standing",
             "operator-job" in open(crontab).read()
             and "9router-go-backup --verify" in open(crontab).read()
             and "9router-go-healthcheck | logger" in open(crontab).read(),
             "crontab: %r" % (open(crontab).read(),))
        # 7a-1. /etc/crontabs/root is written 0600 by crontab itself, and it is
        # where every job's argv lives — a backup line carries the helper path
        # and whatever tokens the operator put in its arguments. cron_set staged
        # the new table with `: > $tmp` under the inherited process umask
        # (0644) and renamed it over the operator's crontab, so the first sync
        # made the whole table world-readable. The mode after the first sync is
        # the claim: the second sync compares and skips, so it is that rename
        # that decides what the file ends up as.
        os.chmod(crontab, 0o600)
        init_command("sync_cron", "1")
        mode_first = os.stat(crontab).st_mode & 0o777
        init_command("sync_cron", "1")
        case("sync_cron keeps the operator's 0600 crontab",
             mode_first == 0o600 and os.stat(crontab).st_mode & 0o777 == 0o600,
             "mode after the first sync: %o, after the second: %o"
             % (mode_first, os.stat(crontab).st_mode & 0o777))
        # 7c. an image with no cron package writes both entries and runs
        # neither: the watchdog and the scheduled backups are dead, with
        # nothing on screen or in the log saying so. postinst already warns
        # for the same shape when /etc/sysupgrade.conf is missing; this is
        # cron's turn. With cron present and enabled, nothing is said.
        marker = os.path.join(varun_dir, "9router-go-cron-absent-warned")

        def cron_state(service, enabled=True, links=("S90cron",)):
            if service:
                write(cron_initd,
                      "#!/bin/sh\nexit 0\n", 0o755)
            elif os.path.exists(cron_initd):
                os.remove(cron_initd)
            for name in ("S90cron", "K90cron"):
                link = os.path.join(rcd_dir, name)
                if os.path.islink(link) or os.path.exists(link):
                    os.remove(link)
            if enabled:
                for name in links:
                    os.symlink(cron_initd, os.path.join(rcd_dir, name))

        cron_state(False)
        r = start(0, "20130", healthcheck='1')
        out = r.stdout or ""
        case("no cron package warns that both features are lost",
             "no cron is running" in out and "health check" in out
             and "scheduled backups" in out and "opkg install cron" in out,
             "out: %r" % (out,))
        case("the warning is logged, not only printed",
             "cron is not installed" in (open(logger_file).read()
                                         if os.path.exists(logger_file) else ""),
             "logger: %r" % (open(logger_file).read() if os.path.exists(logger_file) else None,))
        # Once per boot: the second start says nothing while the marker is there.
        out2 = start(0, "20130", healthcheck='1').stdout or ""
        case("the warning is once per boot, not once per start",
             "no cron is running" not in out2, "out: %r" % (out2,))
        for path in (marker,):
            if os.path.exists(path):
                os.remove(path)
        cron_state(True)
        out3 = start(0, "20130", healthcheck='1').stdout or ""
        case("a running cron is not warned about",
             "no cron is running" not in out3 and "opkg install cron" not in out3,
             "out: %r" % (out3,))
        case("no warning marker is left behind when cron runs",
             not os.path.exists(marker), "marker present")
        # Installed but not enabled at boot: the entries fire after this start
        # and never again, which is the same silent loss.
        cron_state(True, enabled=False)
        for path in (marker,):
            if os.path.exists(path):
                os.remove(path)
        out4 = start(0, "20130", healthcheck='1').stdout or ""
        case("a cron disabled at boot warns too",
             "no cron is running" in out4, "out: %r" % (out4,))
        # A working cron has two rc.d links: the S start link and the K stop
        # link. The glob `*cron*` expands to both words, and busybox `[`
        # rejects the extra one ("binary operator expected"), so the test went
        # false and the absence warning fired on a box whose cron runs. The
        # single-link image the cases above build cannot see it: the two-link
        # device state is the only one the bug needs.
        cron_state(True, links=("S90cron", "K90cron"))
        for path in (marker,):
            if os.path.exists(path):
                os.remove(path)
        out5 = start(0, "20130", healthcheck='1').stdout or ""
        case("two cron rc.d links raise no absent warning",
             "no cron is running" not in out5 and "opkg install cron" not in out5,
             "out: %r" % (out5,))
        # Leave the image healthy for the cases after this one.
        cron_state(True)
        for path in (marker,):
            if os.path.exists(path):
                os.remove(path)

        case("sync_cron is declared in EXTRA_COMMANDS",
             "EXTRA_COMMANDS" in body and "sync_cron" in body.split("EXTRA_COMMANDS")[1][:80],
             "rc.common would drop sync_cron to help")
        # The pkg stub dispatches warn_cron_absent into the real body the way
        # rc.common dispatches an EXTRA_COMMANDS verb, so the verb the install
        # path calls has to be declared in the shipped script.
        extra2 = re.search(r'^EXTRA_COMMANDS="([^"]*)"', body, re.M)
        case("warn_cron_absent is declared in EXTRA_COMMANDS",
             extra2 and "warn_cron_absent" in extra2.group(1).split(),
             "EXTRA_COMMANDS: %r" % (extra2.group(1) if extra2 else None,))

        # 7b. `status_service` is the hook rc.common checks before it falls back
        # to procd's _procd_status, and that fallback answers `running` for any
        # instance ubus knows - including one whose process has already exited.
        # 9router-go-backup stops the gateway to copy the database, and the
        # healthcheck's stop-gate reads this same verdict, so a false `running`
        # is a restart in the middle of a backup copy. Naming the hook is the
        # whole fix: a function called `status` is never reached on a release
        # whose rc.common has the hook.
        case("status is the hook rc.common dispatches to",
             "status_service()" in body and "status_service" not in
             body.split("status_service()")[0][-40:],
             "no status_service hook in the shipped init script")
        extra = re.search(r'^EXTRA_COMMANDS="([^"]*)"', body, re.M)
        case("status stays declared for the releases without the hook",
             extra and "status" in extra.group(1).split(),
             "EXTRA_COMMANDS: %r" % (extra.group(1) if extra else None,))

        # 7j. procd_add_reload_trigger is the call that makes
        # `uci commit 9router-go && reload_config` restart the service on
        # 21.02+, and the prelude used to answer it with a no-op: deleting the
        # line changed shipped behaviour (a port change needs a manual
        # restart) while every case stayed green, because the string appeared
        # once in the whole file - inside the stub itself. The stub records its
        # arguments now, and the case dispatches the shipped function the way
        # rc.common reaches it on a reload.
        trigger_log = os.path.join(tmp, "reload-triggers.log")
        open(trigger_log, "w").close()
        trigger_env = dict(env)
        trigger_env["TRIGGER_LOG"] = trigger_log
        # service_triggers is the last function in the script, so `body` stops
        # before it: splice the remainder back in rather than re-stating it.
        path = os.path.join(tmp, "triggers.sh")
        write(path, prelude + _injected("20130", 1) + retarget(body)
              + "service_triggers()" + init_text.split("service_triggers()", 1)[1]
              + '\nservice_triggers\n')
        r = run([sh, path], trigger_env, cwd=tmp)
        triggered = open(trigger_log).read().split()
        # procd_add_reload_trigger takes CONFIG FILE PATHS, so the recorded
        # argument has to name /etc/config/9router-go — the file `uci commit`
        # changes — or the trigger fires for nothing and a reload_config after
        # a commit leaves the gateway on its old port.
        case("service_triggers registers a reload trigger for the UCI file",
             r.returncode == 0 and triggered == ["/etc/config/9router-go"],
             "exit %d, triggers: %r" % (r.returncode, triggered))

        # Both answers come from the process table, through both entry points a
        # real rc.common can take, so the verdict the healthcheck reads is the
        # shipped probe on every supported release rather than procd's.
        def status_verdict(pidof_rc, hook):
            pidof_stub = os.path.join(tmp, "pidof-stub")
            write(pidof_stub,
                  "#!/bin/sh\n"
                  "if [ -f %s ]; then echo 1234; exit %d; else exit %d; fi\n"
                  % (shquote(sh_path(os.path.join(tmp, "pidof-alive"))),
                     pidof_rc, pidof_rc), 0o755)
            path = os.path.join(tmp, "status_%s.sh" % hook)
            call = ("type status_service >/dev/null 2>&1 && "
                    "status_service") if hook == "hook" else "status"
            write(path, prelude
                  + _injected("20130", 1)
                  + retarget(body).replace('pidof "$NAME"',
                                           '"%s" "$NAME"' % sh_path(pidof_stub))
                  + '\n%s; echo "rc=$?"\n' % call)
            alive = os.path.join(tmp, "pidof-alive")
            if pidof_rc == 0:
                write(alive, "1\n", 0o644)
            elif os.path.exists(alive):
                os.remove(alive)
            return run([sh, path], env).stdout

        out = status_verdict(0, "hook")
        case("status_service reports running for a live process",
             out.splitlines()[:2] == ["running", "rc=0"], "out: %r" % (out,))
        out = status_verdict(1, "hook")
        case("status_service reports not running for a stopped one",
             out.splitlines()[:2] == ["not running", "rc=1"], "out: %r" % (out,))
        out = status_verdict(1, "verb")
        case("the status verb answers the same verdict on the old rc.common",
             out.splitlines()[:2] == ["not running", "rc=1"], "out: %r" % (out,))
        out = status_verdict(0, "verb")
        case("the status verb reports running for a live process",
             out.splitlines()[:2] == ["running", "rc=0"], "out: %r" % (out,))
        # 7a'. the scheduled backup's entry, owned by the init script the same
        # way: one line carrying the helper's path, rewritten not appended,
        # removed when the schedule is off or the package is removed.
        case("sync_backup_cron is declared in EXTRA_COMMANDS",
             "EXTRA_COMMANDS" in body and "sync_backup_cron" in body.split("EXTRA_COMMANDS")[1][:120],
             "rc.common would drop sync_backup_cron to help")

        def backup_cron_command(action, *args, **overrides):
            # Same dispatch shape as init_command: rc.common shifts the command
            # name away, so the requested state lands in $1.
            injected = dict(
                schedule="daily",
                btime="03:30",
                healthcheck=0,
            )
            injected.update(overrides)
            path = os.path.join(tmp, "cmd_backup_cron.sh")
            write(path, prelude
                  + _injected("20130", 0)
                  + "CFG_healthcheck=%s\n" % injected["healthcheck"]
                  + "CFG_backup_schedule=%s\n" % shquote(injected["schedule"])
                  + "CFG_backup_time=%s\n" % shquote(injected["btime"])
                  + retarget(body)
                  + '\ninitscript="$1"\naction="$2"\nshift 2\n"$action" "$@"\n')
            return run([sh, path, "9router-go", action] + list(args), env, cwd=tmp)

        backup_cron_command("sync_backup_cron", "1")
        lines = [l.strip() for l in open(crontab) if "# 9router-go:backup" in l]
        case("sync_backup_cron installs the daily entry",
             lines == ["30 3 * * * /usr/bin/9router-go-backup scheduled # 9router-go:backup"],
             "lines: %r" % (lines,))
        backup_cron_command("sync_backup_cron", "1")
        lines = owned("backup")
        case("sync_backup_cron is idempotent", len(lines) == 1,
             "lines: %r" % (lines,))
        case("sync_backup_cron keeps the operator's own cron jobs",
             "operator-job" in open(crontab).read(), "operator job lost")
        # weekly moves the day-of-week field, and the time is taken from
        # backup_time: a schedule an operator can read is one they can type.
        backup_cron_command("sync_backup_cron", "1", schedule="weekly", btime="23:05")
        lines = [l.strip() for l in open(crontab) if "# 9router-go:backup" in l]
        case("a weekly schedule runs on Sunday",
             lines == ["5 23 * * 0 /usr/bin/9router-go-backup scheduled # 9router-go:backup"],
             "lines: %r" % (lines,))
        # off installs nothing, and any other value is treated as off rather
        # than as a schedule nobody defined.
        backup_cron_command("sync_backup_cron", "1", schedule="hourly")
        case("an unknown schedule installs no entry",
             not owned("backup"),
             "crontab: %r" % (open(crontab).read(),))
        # A malformed time falls back to 03:30 instead of disabling the
        # schedule, and a missing colon falls back the same way.
        backup_cron_command("sync_backup_cron", "1", btime="2500")
        lines = [l.strip() for l in open(crontab) if "# 9router-go:backup" in l]
        case("a malformed backup_time falls back to 03:30",
             lines == ["30 3 * * * /usr/bin/9router-go-backup scheduled # 9router-go:backup"],
             "lines: %r" % (lines,))
        backup_cron_command("sync_backup_cron", "1", btime="aa:bb")
        lines = [l.strip() for l in open(crontab) if "# 9router-go:backup" in l]
        case("a non-numeric backup_time falls back to 03:30",
             lines == ["30 3 * * * /usr/bin/9router-go-backup scheduled # 9router-go:backup"],
             "lines: %r" % (lines,))
        # A value that is not exactly HH:MM is malformed by the same
        # contract, and the split that reads the two fields is what makes it
        # dangerous: `${hhmm%%:*}` takes the FIRST field and `${hhmm##*:}` the
        # LAST, so '12:30:45' - a time with seconds pasted from a clock -
        # rendered the backup at 12:45, '12:' at 12:30 and '9:30:00' at 09:00.
        # Every one of those is a valid cron time, so nothing logged and
        # nothing failed: the scheduled backup silently ran at an hour nobody
        # asked for, while the LuCI page refuses the same value on the spot
        # and the runtime's own comment promises the 03:30 fallback for a
        # malformed value.
        for btime in ("12:30:45", "12:", "9:30:00"):
            backup_cron_command("sync_backup_cron", "1", btime=btime)
            lines = [l.strip() for l in open(crontab) if "# 9router-go:backup" in l]
            case("a backup_time that is not HH:MM (%r) falls back to 03:30" % btime,
                 lines == ["30 3 * * * /usr/bin/9router-go-backup scheduled # 9router-go:backup"],
                 "lines: %r" % (lines,))
        # A numeric backup_time too long for the shell: the range tests read
        # their operands as integers, and `[` fails a 20-digit field - a stuck
        # key in backup_time - with "integer expected" instead of answering,
        # so the clamp never runs and the raw value is written into
        # /etc/crontabs/root, where cron cannot parse the line: the scheduled
        # backup never runs while every start reports success. A valid HH:MM
        # field is at most two digits, so the length test both guards the
        # parse and settles the range, exactly like mem_limit and nofile_limit.
        # stderr is asserted clean because the arithmetic error is the tell.
        for btime in ("99999999999999999999:30", "03:99999999999999999999"):
            r = backup_cron_command("sync_backup_cron", "1", btime=btime)
            lines = [l.strip() for l in open(crontab) if "# 9router-go:backup" in l]
            case("an oversized backup_time field (%s) falls back to 03:30" % btime,
                 lines == ["30 3 * * * /usr/bin/9router-go-backup scheduled # 9router-go:backup"],
                 "lines: %r" % (lines,))
            case("an oversized backup_time field (%s) leaves stderr clean" % btime,
                 r.stderr.strip() == "", "stderr: %r" % (r.stderr[-200:],))
        # A single zero is a time, not a typo: `0:0` is midnight and `10:0`
        # is ten o'clock. The leading zero is dropped with a plain
        # parameter expansion, which also eats a lone one, so a field that
        # was zero renders empty and every later cron field shifts one
        # place left - cron cannot parse the line, and the scheduled backup
        # silently never runs while every start reports success. Every
        # other numeric strip in the package (port, mem_limit, nofile_limit,
        # the health check's threshold and timeout) keeps its length guard;
        # this is the one that lost it.
        for btime, want in (("0:0", "0 0 * * *"),
                            ("0:30", "30 0 * * *"),
                            ("10:0", "0 10 * * *")):
            backup_cron_command("sync_backup_cron", "1", btime=btime)
            lines = [l.strip() for l in open(crontab) if "# 9router-go:backup" in l]
            case("a lone-zero backup_time field (%s) keeps both cron fields" % btime,
                 lines == [want + " /usr/bin/9router-go-backup scheduled # 9router-go:backup"],
                 "lines: %r" % (lines,))
        backup_cron_command("sync_backup_cron", "0")
        case("sync_backup_cron 0 removes the entry",
             not owned("backup"),
             "crontab: %r" % (open(crontab).read(),))
        case("sync_backup_cron 0 leaves the operator's helper line standing",
             "9router-go-backup --verify" in open(crontab).read(),
             "crontab: %r" % (open(crontab).read(),))
        # 7a''. rc.common shifts the command name away before it dispatches an
        # EXTRA_COMMANDS verb, so a bare `9router-go sync_cron` delivers $1=''
        # and `sync_cron on` delivers 'on'. cron_set installs only on exactly
        # '1' and removes on everything else, so both spellings used to delete
        # the entry, exit 0, and print nothing — a silent uninstall of the
        # watchdog (or the scheduled backups). Each verb is dispatched the
        # way rc.common does it: name shifted away, so the requested state
        # lands in $1 and an absent one shows up as one empty argument.
        write(crontab,
              "*/5 * * * * /usr/bin/operator-job\n"
              "0 4 * * * /usr/bin/9router-go-backup --verify\n"
              "*/2 * * * * /usr/bin/9router-go-healthcheck | logger -t probe\n",
              0o644)
        init_command("sync_cron", "1")
        backup_cron_command("sync_backup_cron", "1")
        for label, args in [("an empty state", [""]),
                            ("a spelled state", ["on"]),
                            ("no argument at all", []),
                            ("a junk state", ["yes"])]:
            r = init_command("sync_cron", *args)
            out = (r.stdout or "") + (r.stderr or "")
            case("sync_cron with %s leaves the probe line standing" % label,
                 len(owned("healthcheck")) == 1
                 and "9router-go-healthcheck | logger" in open(crontab).read(),
                 "lines: %r, crontab: %r" % (owned("healthcheck"),
                                             open(crontab).read()))
            case("sync_cron with %s returns non-zero" % label,
                 r.returncode != 0,
                 "exit %d, out %r" % (r.returncode, out[-200:]))
            case("sync_cron with %s names the usage" % label,
                 "usage" in out and "sync_cron" in out,
                 "out: %r" % (out[-200:],))
        for label, args in [("an empty state", [""]),
                            ("a spelled state", ["on"]),
                            ("no argument at all", []),
                            ("a junk state", ["yes"])]:
            r = backup_cron_command("sync_backup_cron", *args)
            out = (r.stdout or "") + (r.stderr or "")
            case("sync_backup_cron with %s leaves the backup line standing" % label,
                 len(owned("backup")) == 1
                 and "9router-go-backup --verify" in open(crontab).read(),
                 "lines: %r, crontab: %r" % (owned("backup"),
                                             open(crontab).read()))
            case("sync_backup_cron with %s returns non-zero" % label,
                 r.returncode != 0,
                 "exit %d, out %r" % (r.returncode, out[-200:]))
            case("sync_backup_cron with %s names the usage" % label,
                 "usage" in out and "sync_backup_cron" in out,
                 "out: %r" % (out[-200:],))
        # 0 and 1 still work on both verbs, which is the whole documented
        # surface: the guard refuses what is not a state, not the state.
        init_command("sync_cron", "1")
        case("sync_cron 1 still installs the line after the refusals",
             len(owned("healthcheck")) == 1, "lines: %r" % (owned("healthcheck"),))
        backup_cron_command("sync_backup_cron", "1")
        case("sync_backup_cron 1 still installs the line after the refusals",
             len(owned("backup")) == 1, "lines: %r" % (owned("backup"),))
        init_command("sync_cron", "0")
        backup_cron_command("sync_backup_cron", "0")
        case("sync_cron 0 and sync_backup_cron 0 still remove the lines",
             not owned("healthcheck") and not owned("backup"),
             "lines: %r" % (cron_lines(),))
        case("the refused spellings left the operator's own job alone",
             "operator-job" in open(crontab).read(),
             "crontab: %r" % (open(crontab).read(),))
        # The default schedule installs nothing on a config that predates the
        # options: an upgrade must not start writing backups nobody asked for.
        write(crontab, "*/5 * * * * /usr/bin/operator-job\n", 0o644)
        backup_cron_command("sync_backup_cron", "1", schedule="", btime="")
        case("an absent schedule installs nothing",
             "9router-go-backup" not in open(crontab).read(),
             "crontab: %r" % (open(crontab).read(),))
        write(crontab, "*/5 * * * * /usr/bin/operator-job\n", 0o644)
        # 7b. a deliberately stopped service is not a failure. backup stops
        # the gateway to copy the database; counting that as a failed probe
        # could reach the threshold and restart it mid-copy.
        os.remove(running_flag)
        write(status, "1\n", 0o644)
        if os.path.exists(counter):
            os.remove(counter)
        run([sh, hc_path], env2)
        case("a stopped service is not counted as a failed probe",
             not os.path.exists(counter), "counter: %r" % (
                 open(counter).read() if os.path.exists(counter) else None,))
        # 7b'. the gate must only skip on a verdict that names the service
        # stopped. 18.06/19.07 do not register `status` as an rc.common
        # action, so the call falls through to `help` and its first line is
        # not `running`. Skipping on that would silently disable the
        # watchdog on the oldest supported releases, so anything the stub
        # cannot classify as "not running" from procd is treated as "probe
        # anyway". Each verdict below is pinned against the counter the
        # probe writes.
        env4 = dict(env2)
        write(status, "1\n", 0o644)
        if os.path.exists(counter):
            os.remove(counter)
        # (a) a bare `running` verdict, as 21.02+ emits.
        env4["INITD_STATUS_OUT"] = "running"
        run([sh, hc_path], env4)
        case("a bare 'running' verdict probes", os.path.exists(counter),
             "counter: %r" % (open(counter).read() if os.path.exists(counter) else None,))
        # (b) the 18.06/19.07 help output when `status` is not an action.
        # The first line of `rc.common help` on those releases does not
        # name the service state.
        env4["INITD_STATUS_OUT"] = "Usage: /etc/init.d/9router-go [command]"
        if os.path.exists(counter):
            os.remove(counter)
        run([sh, hc_path], env4)
        case("an unrecognised status verdict (18.06 help) still probes",
             os.path.exists(counter),
             "counter: %r" % (open(counter).read() if os.path.exists(counter) else None,))
        # (c) an explicit `not running` verdict still skips, because it is
        # the one case the gate exists to catch.
        env4["INITD_STATUS_OUT"] = "not running"
        if os.path.exists(counter):
            os.remove(counter)
        run([sh, hc_path], env4)
        case("a 'not running' verdict skips the probe",
             not os.path.exists(counter),
             "counter: %r" % (open(counter).read() if os.path.exists(counter) else None,))
        # (d) a `stopped` verdict also skips — 19.07 procd's status_service
        # reports `stopped` for a service that has exited.
        env4["INITD_STATUS_OUT"] = "stopped"
        if os.path.exists(counter):
            os.remove(counter)
        run([sh, hc_path], env4)
        case("a 'stopped' verdict skips the probe",
             not os.path.exists(counter),
             "counter: %r" % (open(counter).read() if os.path.exists(counter) else None,))
        # 7b''. the stop-gate must clear the state it keeps, or a deliberate
        # stop becomes a trap for the next failing run. A gateway stopped
        # for an hour - a backup copy in progress, an operator's `stop` -
        # exits the probe here, but the failure counter and the backoff
        # expiry survive it: the next failing run then restarts the gateway
        # after ONE failure instead of THRESHOLD (a counter that already
        # reads 5 of 3), and the backoff suppresses probes for a window the
        # stop should have cleared. Only the success path cleared the two
        # files; the gate exits for the same reason and has to leave the
        # same clean slate, for both spellings procd reports.
        for verdict in ("not running", "stopped"):
            backoff_marker = os.path.join(run_dir,
                                          "9router-go-healthcheck.backoff")
            write(counter, "5\n", 0o644)
            write(backoff_marker, str(int(time.time()) + 86400), 0o644)
            env4["INITD_STATUS_OUT"] = verdict
            r = run([sh, hc_path], env4)
            case("a '%s' verdict clears the failure counter and the "
                 "backoff window" % verdict,
                 r.returncode == 0 and not os.path.exists(counter)
                 and not os.path.exists(backoff_marker),
                 "rc %d, counter %r, marker %r" % (
                     r.returncode,
                     open(counter).read() if os.path.exists(counter) else None,
                     open(backoff_marker).read() if os.path.exists(backoff_marker) else None))
        # Restore the flag file the remaining cases assume.
        write(running_flag, "1\n", 0o644)
        # 7c. a non-numeric port must not turn every probe into a failure.
        # The URL is what the stub records, so this asserts the fallback the
        # script applies rather than the probe outcome.
        write(running_flag, "1\n", 0o644)
        env3 = dict(env)
        env3["UCI_PORT"] = "not-a-port"
        run([sh, hc_path], env3)
        probed = open(status + ".args").read().strip() if os.path.exists(status + ".args") else ""
        case("a non-numeric port falls back to the default URL",
             probed.endswith(":20130/health"), "probed: %r" % (probed,))
        # The same magnitude bound on the probe's read: the option is only used
        # to build a URL, but an unbindable number in that URL fails every probe
        # and restarts a healthy gateway every healthcheck_threshold minutes
        # forever. The service clamps it, so the two must not disagree.
        write(running_flag, "1\n", 0o644)
        env3["UCI_PORT"] = "99999999999999999999"
        run([sh, hc_path], env3)
        probed = open(status + ".args").read().strip() if os.path.exists(status + ".args") else ""
        case("an oversized port probes the default URL",
             probed.endswith(":20130/health"), "probed: %r" % (probed,))
        # The wildcard spellings. '' (empty), '0.0.0.0' and '::' all listen on
        # every interface, and the probe reaches a wildcard bind on loopback —
        # the one address it always serves. The script's case maps all three to
        # 127.0.0.1, and the doc used to promise an operator who set '::' for
        # dual-stack a bracketed URL the script never fetches. Two of the three
        # are named here; the empty host is the case every other row assumes.
        for wildcard in ("::", "0.0.0.0"):
            envw = dict(env)
            envw["UCI_HOST"] = wildcard
            run([sh, hc_path], envw)
            probed = open(status + ".args").read().strip() if os.path.exists(status + ".args") else ""
            case("a wildcard host (%s) is probed on loopback" % wildcard,
                 probed.split()[-1:] == ["http://127.0.0.1:20130/health"],
                 "probed: %r" % (probed,))
        # 7e. an un-bindable host must not fail every probe: the watchdog would
        # restart the wedged gateway every healthcheck_threshold minutes
        # forever. The probe falls back to loopback, the same way the empty
        # and wildcard spellings already do. Two spellings the old rule read as
        # bind addresses: a hex-only host:port pair ('abcd:20130', every
        # character a hex digit, so the "a colon may only appear among hex
        # digits" rule let it through) and an IPv6 zone id ('fe80::1%eth0',
        # whose non-hex characters all sit after the last colon). The probe
        # builds http://[<host>]:<port>/health for either, an address busybox
        # wget cannot parse, so every probe fails and the watchdog restarts a
        # gateway the service binds fine — the init script refuses both values.
        # The "two colons or more is an IPv6 literal" half of the rule let a
        # MAC's spelling through the same way: the probe URL
        # http://[aa:bb:cc:dd:ee:ff]:<port>/health fails forever, so the
        # watchdog restarts the gateway every threshold minutes on top of the
        # respawn loop the service is already in.
        for bad in ("not a host", "localhost:20130", "http://192.168.1.10",
                    "abcd:20130", "fe80::1%eth0",
                    "aa:bb:cc:dd:ee:ff", "fe80:12:34", "1:2:3",
                    # the same reject-list gap the service carried: a value
                    # whose only sin is a character outside the hostname/
                    # address set (a pasted userinfo prefix, a stray ';', a
                    # glob, a trailing '~'). The probe URL is built from the
                    # stored value, so each of them is an address busybox wget
                    # cannot parse — every minute, the restart churn
                    # healthcheck_threshold exists to prevent.
                    "192.168.1.1;reboot", "user@192.168.1.1",
                    "192.168.1.1,10.0.0.1", "192.168.1.1#x", "host*",
                    "a'b", "192.168.1.1~", "{a}"):
            env5 = dict(env)
            env5["UCI_HOST"] = bad
            run([sh, hc_path], env5)
            probed = open(status + ".args").read().strip() if os.path.exists(status + ".args") else ""
            case("an un-bindable host (%s) probes loopback" % bad.strip(),
                 "http://127.0.0.1:" in probed, "probed: %r" % (probed,))
        # 7e-2. an underscore hostname is a legal DNS label the runtime
        # resolves, and the charset test refuses every byte outside the
        # address/hostname set — the same refusal the service makes, on the
        # same value, falling back to loopback. The probe's fallback is the
        # right behaviour (a probe that names the refused spelling fails
        # forever and restarts a healthy gateway), but the fallback has to
        # be visible: the operator reading the log must be able to tell a
        # refused legal hostname from a value the runtime refuses outright.
        open(logger_file, "w").close()
        for legal in ("my_router", "router_1"):
            env5 = dict(env)
            env5["UCI_HOST"] = legal
            run([sh, hc_path], env5)
            probed = open(status + ".args").read().strip() if os.path.exists(status + ".args") else ""
            case("an underscore host (%r) probes loopback" % legal,
                 "http://127.0.0.1:" in probed, "probed: %r" % (probed,))
        hc_logged = (open(logger_file).read()
                     if os.path.exists(logger_file) else "")
        case("a charset-refused host is logged distinctly, naming the fallback",
             "refused by the charset test" in hc_logged
             and "my_router" in hc_logged
             and "127.0.0.1" in hc_logged,
             "logger: %r" % (hc_logged,))
        # 7f. an IPv6 literal survives the host guard (a colon among hex digits
        # is an address, not a host:port), and busybox wget cannot parse it
        # unbracketed: "http://2001:db8::1:20130" is one bad address, so every
        # probe fails and the watchdog restarts a healthy gateway every
        # healthcheck_threshold minutes forever. Brackets are the form busybox
        # parses, so the bracketed URL is what must reach the stub wget. The
        # full eight-group spelling is the uncompressed form of the same
        # address and has to survive it too.
        for v6 in ("::1", "2001:db8::1", "2001:db8:0:0:0:0:0:1"):
            env6 = dict(env)
            env6["UCI_HOST"] = v6
            run([sh, hc_path], env6)
            probed = open(status + ".args").read().strip() if os.path.exists(status + ".args") else ""
            case("an IPv6 host (%s) is probed bracketed" % v6,
                 probed.split()[-1:] == ["http://[%s]:20130/health" % v6],
                 "probed: %r" % (probed,))
        # 7g. the same guard in the probe, and the dotted-quad IPv6 spelling
        # is the case the two guards disagreed with the runtime on. The
        # IPv4-mapped form ('::ffff:192.168.1.1') is bound by the kernel as
        # the IPv4 address, so the probe reaches it plain - the bracketed
        # spelling is reserved for the addresses that are IPv6 all the way
        # through, and a probe aimed at loopback for a mapped bind fails
        # every minute, so the watchdog restarts a healthy gateway every
        # healthcheck_threshold minutes forever.
        for mapped, want in (("::ffff:192.168.1.1", "192.168.1.1"),
                             ("::FFFF:192.168.1.1", "192.168.1.1"),
                             ("::ffff:127.0.0.1", "127.0.0.1")):
            env7 = dict(env)
            env7["UCI_HOST"] = mapped
            run([sh, hc_path], env7)
            probed = open(status + ".args").read().strip() if os.path.exists(status + ".args") else ""
            case("an IPv4-mapped host (%s) is probed as plain IPv4" % mapped,
                 probed.split()[-1:] == ["http://%s:20130/health" % want],
                 "probed: %r" % (probed,))
        # The same mapped address written all in hex. RFC 4291 allows both
        # spellings, Go's netip parses both, and the guard above - like the
        # init script's - binds both as the IPv4 address. The URL case below
        # special-cased the mapped form on the assumption that its tail is a
        # dotted quad, and the all-hex spelling has none: `${host##*:}` then
        # yields the last group alone, so the probed URL was
        # http://101:20130/health - a host nothing serves, once a minute,
        # which is exactly the restart churn healthcheck_threshold exists to
        # prevent. A mapped spelling with no dotted quad is an IPv6 literal
        # like any other, so it gets the bracketed URL that names the address
        # the gateway binds.
        for mapped in ("::ffff:c0a8:101", "::FFFF:C0A8:101",
                       "0:0:0:0:0:ffff:c0a8:101", "::ffff:0a00:0001"):
            envm = dict(env)
            envm["UCI_HOST"] = mapped
            run([sh, hc_path], envm)
            probed = open(status + ".args").read().strip() if os.path.exists(status + ".args") else ""
            case("an all-hex IPv4-mapped host (%s) is probed as the address it binds" % mapped,
                 probed.split()[-1:] == ["http://[%s]:20130/health" % mapped],
                 "probed: %r" % (probed,))
        # A dotted-quad tail that is not the IPv4-mapped prefix is an IPv6
        # address all the way through, so it keeps the bracketed form every
        # other literal gets.
        for v6 in ("2001:db8::192.168.1.1", "1:2:3:4:5:6:192.168.1.1",
                   "::192.168.1.1"):
            env7 = dict(env)
            env7["UCI_HOST"] = v6
            run([sh, hc_path], env7)
            probed = open(status + ".args").read().strip() if os.path.exists(status + ".args") else ""
            case("a dotted-quad IPv6 host (%s) is probed bracketed" % v6,
                 probed.split()[-1:] == ["http://[%s]:20130/health" % v6],
                 "probed: %r" % (probed,))
        # A dotted-quad tail that is not the IPv4-mapped low 32 bits. The URL
        # case above special-cased every value starting with `::ffff:` that
        # carries a dot as the mapped spelling, and netip reads only the quad
        # in the final two groups after an exact `::ffff:` as mapped:
        # '::ffff:0:192.168.1.1' is the IPv6 address ::ffff:0:c0a8:101, the
        # listener binds that IPv6 address, and the probe aimed plain IPv4 at
        # 192.168.1.1 - a host nothing answers on, once a minute, the restart
        # churn healthcheck_threshold exists to prevent. The bracketed URL
        # names the address the gateway actually binds, the same form every
        # other literal gets.
        for v6 in ("::ffff:0:192.168.1.1", "::ffff:10:192.168.1.1",
                   "::ffff:0:0:192.168.1.1"):
            env7 = dict(env)
            env7["UCI_HOST"] = v6
            run([sh, hc_path], env7)
            probed = open(status + ".args").read().strip() if os.path.exists(status + ".args") else ""
            case("a dotted-quad IPv6 host (%s) is probed bracketed" % v6,
                 probed.split()[-1:] == ["http://[%s]:20130/health" % v6],
                 "probed: %r" % (probed,))
        # The spellings netip refuses still probe loopback, beside the hex
        # spellings above.
        for bad in ("::ffff:192.168.001.1", "::ffff:999.1.1.1",
                    "1:2:3:4:5:6:7:192.168.1.1",
                    "fe80::192.168.1.1%eth0", "::ffff:192.168.1.1.5"):
            env7 = dict(env)
            env7["UCI_HOST"] = bad
            run([sh, hc_path], env7)
            probed = open(status + ".args").read().strip() if os.path.exists(status + ".args") else ""
            case("an un-bindable dotted-quad host (%s) probes loopback" % bad.strip(),
                 "http://127.0.0.1:" in probed, "probed: %r" % (probed,))
        # The colon-free half of the same divergence: netip reads a
        # digits-and-dots value as an address only when it is a canonical
        # dotted quad, and a lookup that fails takes the gateway down on
        # start - which the probe then reports as a failed /health every
        # minute, restarting the wedged gateway every
        # healthcheck_threshold minutes forever. The probe falls back to
        # loopback for these spellings, the way the service refuses them.
        for bad in ("192.168.001.1", "192.168.1.999", "1.2.3.4.5",
                    "192.168.1.1.5", "192.168.1.", ".192.168.1"):
            env7 = dict(env)
            env7["UCI_HOST"] = bad
            run([sh, hc_path], env7)
            probed = open(status + ".args").read().strip() if os.path.exists(status + ".args") else ""
            case("an un-bindable IPv4 host (%s) probes loopback" % bad.strip(),
                 "http://127.0.0.1:" in probed, "probed: %r" % (probed,))
        # 7d. healthcheck_backoff: a watchdog restart buys the gateway minutes
        # of quiet. Without it, the probe runs one minute after the restart,
        # counts healthcheck_threshold more failures, and restarts the gateway
        # again — every threshold minutes forever, on a box that was never
        # given the time to become healthy. The option is minutes; the marker
        # holds the epoch the window ends at, written beside the failure
        # counter. UCI_BACKOFF answers the option lookup (as UCI_PORT does for
        # the port) so the value reaches the real script text.
        backoff_file = os.path.join(run_dir, "9router-go-healthcheck.backoff")
        # The throttle's marker: the epoch of the last watchdog restart. It
        # is state like any other, so the isolation helper drops it.
        restart_marker = os.path.join(run_dir, "9router-go-healthcheck.restarted")
        wget_args = status + ".args"

        def backoff_state():
            for path in (backoff_file, counter, wget_args, restart_marker):
                if os.path.exists(path):
                    os.remove(path)

        def arm_backoff(seconds_from_now):
            # The marker is an epoch, exactly as the script writes it.
            write(backoff_file, str(int(time.time()) + seconds_from_now), 0o644)

        # (a) inside the window the probe does not fire: no wget is recorded
        # and the failure counter is untouched, so the restart that just
        # happened is not counted against the gateway a second time.
        backoff_state()
        env5 = dict(env2)
        env5["UCI_BACKOFF"] = "10"
        arm_backoff(600)
        write(status, "1\n", 0o644)
        r = run([sh, hc_path], env5)
        case("a live backoff window suppresses the probe",
             r.returncode == 0 and not os.path.exists(wget_args)
             and not os.path.exists(counter),
             "rc %d, wget %r, counter %r" % (
                 r.returncode, os.path.exists(wget_args),
                 open(counter).read() if os.path.exists(counter) else None))
        # (b) the probe resumes once the window passes. The window here is two
        # seconds rather than a minute so the wait stays inside a fast gate;
        # the marker the script compares against is the same one a real
        # restart leaves behind.
        backoff_state()
        arm_backoff(2)
        write(status, "1\n", 0o644)
        run([sh, hc_path], env5)
        suppressed = not os.path.exists(wget_args) and not os.path.exists(counter)
        time.sleep(3)
        r = run([sh, hc_path], env5)
        got = open(counter).read().strip() if os.path.exists(counter) else None
        case("the probe resumes once the window passes",
             r.returncode == 0 and suppressed and got == "1"
             and os.path.exists(wget_args),
             "rc %d, suppressed %r, counter %r, wget %r" % (
                 r.returncode, suppressed, got, os.path.exists(wget_args)))
        # (c) a probe that succeeds clears the marker, so a gateway that came
        # up early is monitored again from the next minute instead of staying
        # quiet until a window it no longer needs. The window elapses first,
        # as in (b), so the probe that succeeds is one the script actually ran.
        backoff_state()
        arm_backoff(2)
        write(status, "1\n", 0o644)
        run([sh, hc_path], env5)
        time.sleep(3)
        write(status, "0\n", 0o644)
        r = run([sh, hc_path], env5)
        case("a successful probe clears the backoff marker",
             r.returncode == 0 and os.path.exists(wget_args)
             and not os.path.exists(backoff_file) and not os.path.exists(counter),
             "rc %d, wget %r, marker %r, counter %r" % (
                 r.returncode, os.path.exists(wget_args),
                 open(backoff_file).read() if os.path.exists(backoff_file) else None,
                 open(counter).read() if os.path.exists(counter) else None))
        # (d) a malformed value is ignored like threshold and timeout: the
        # numeric guard has to run before the comparison, both because
        # `set -e` would abort the probe on the first run and because a value
        # that does not parse must not read as a live window.
        backoff_state()
        env6 = dict(env2)
        env6["UCI_BACKOFF"] = "ten"
        arm_backoff(600)
        write(status, "1\n", 0o644)
        r = run([sh, hc_path], env6)
        got = open(counter).read().strip() if os.path.exists(counter) else None
        case("a non-numeric backoff is ignored",
             r.returncode == 0 and got == "1" and os.path.exists(wget_args),
             "rc %d, counter %r, wget %r" % (
                 r.returncode, got, os.path.exists(wget_args)))
        # (e) the path a real box takes: three failures, the restart, and then
        # a window of quiet. This pins the marker the script itself writes, so
        # the arithmetic and the printf are covered rather than only the read.
        backoff_state()
        env7 = dict(env2)
        env7["UCI_BACKOFF"] = "10"
        write(status, "1\n", 0o644)
        open(restart_log, "w").close()
        for _ in range(3):
            run([sh, hc_path], env7)
        armed = open(backoff_file).read().strip() if os.path.exists(backoff_file) else ""
        # Drop what the three failing probes recorded, so the next case can
        # tell "no probe" from "a probe that ran a second ago".
        for path in (wget_args, counter):
            if os.path.exists(path):
                os.remove(path)
        r = run([sh, hc_path], env7)
        case("a watchdog restart arms the backoff window",
             r.returncode == 0 and "x" in open(restart_log).read()
             and armed.isdigit() and int(armed) > int(time.time())
             and not os.path.exists(wget_args) and not os.path.exists(counter),
             "rc %d, marker %r, restarted %r, wget %r, counter %r" % (
                 r.returncode, armed, open(restart_log).read().strip(),
                 os.path.exists(wget_args), os.path.exists(counter)))
        # 7f. leading zeros. POSIX arithmetic reads a leading 0 as octal, so
        # `08` is not valid octal: under set -e the script dies at the line that
        # arms the window — after the restart the backoff was bought for, so
        # the churn continues — and `010` silently means eight minutes, not
        # ten. An operator writes these from a restored config or the CLI,
        # neither of which validates the way the LuCI form's uinteger does.
        backoff_state()
        env8 = dict(env2)
        env8["UCI_BACKOFF"] = "08"
        write(status, "1\n", 0o644)
        open(restart_log, "w").close()
        for _ in range(3):
            run([sh, hc_path], env8)
        armed = open(backoff_file).read().strip() if os.path.exists(backoff_file) else ""
        case("an octal-looking backoff still arms the window",
             armed.isdigit() and int(armed) > int(time.time()),
             "marker %r" % (armed,))
        backoff_state()
        env9 = dict(env2)
        env9["UCI_BACKOFF"] = "010"
        write(status, "1\n", 0o644)
        open(restart_log, "w").close()
        for _ in range(3):
            run([sh, hc_path], env9)
        armed = open(backoff_file).read().strip() if os.path.exists(backoff_file) else ""
        case("a zero-padded backoff counts decimal minutes",
             armed.isdigit()
             and 540 <= int(armed) - int(time.time()) <= 660,
             "marker %r (%d minutes out)" % (armed, (int(armed) - int(time.time())) // 60 if armed.isdigit() else -1))
        # 7g. a stuck key in a magnitude-read option. Both ranges the probe
        # uses are arithmetic, and every POSIX shell - busybox ash included -
        # answers an operand it cannot parse with an error instead of an
        # answer, so `[ 1 -ge 99999999999999999999 ]` prints "integer
        # expected" and takes the false branch. That is two live defects, and
        # the shipped script carried neither bound the init script applies to
        # port, mem_limit and nofile_limit:
        #   - healthcheck_threshold: the restart below never fires, so a
        #     wedged gateway stays wedged forever while cron mails the shell
        #     error to root every minute;
        #   - healthcheck_timeout: busybox wget refuses a value it cannot
        #     parse outright ("wget: invalid number") and exits non-zero, so
        #     every probe of a healthy gateway counts as a failure and the
        #     watchdog restarts it every healthcheck_threshold minutes.
        # The backoff read follows the same shape, and an oversized one there
        # is ignored the way a non-numeric one is: the probe runs, the window
        # is not armed, and no error reaches the log. Each case asserts the
        # behaviour the bound buys, so it fails against the unguarded script
        # with the shell's own error text as the tell.
        backoff_state()
        envT = dict(env2)
        envT["UCI_THRESHOLD"] = "99999999999999999999"
        write(status, "1\n", 0o644)
        open(restart_log, "w").close()
        for _ in range(3):
            r = run([sh, hc_path], envT)
        case("an oversized healthcheck_threshold still restarts a wedged gateway",
             "x" in open(restart_log).read() and r.returncode == 0,
             "rc %d, restarted %r" % (r.returncode,
                                      open(restart_log).read().strip()))
        case("an oversized healthcheck_threshold leaves stderr clean",
             r.stderr.strip() == "", "stderr: %r" % (r.stderr[-200:],))
        backoff_state()
        envS = dict(env2)
        envS["UCI_TIMEOUT"] = "99999999999999999999"
        write(status, "1\n", 0o644)
        r = run([sh, hc_path], envS)
        probed = open(wget_args).read().strip() if os.path.exists(wget_args) else ""
        case("an oversized healthcheck_timeout probes with the default timeout",
             "-T 5 " in probed and probed.endswith(":20130/health"),
             "probed: %r" % (probed,))
        case("an oversized healthcheck_timeout leaves stderr clean",
             r.returncode == 0 and r.stderr.strip() == "",
             "rc %d, stderr %r" % (r.returncode, r.stderr[-200:]))
        # 7h. healthcheck_timeout=0 is not a timeout. The numeric guard above
        # lets 0 through and both magnitude bounds look upward only, so the
        # probe runs as `wget -q -T 0 ...` and busybox wget reads a zero
        # deadline as no deadline at all (its read alarm is cancelled): a
        # listener that accepts the connection and never answers hangs the
        # probe for as long as the kernel keeps the socket open. That is the
        # one failure the watchdog exists to catch, and it never fires — and
        # since cron runs its jobs one at a time, the scheduled backup never
        # runs either. Every other bound in this guard, and every one the init
        # script applies to port, mem_limit and nofile_limit, reads a value
        # that cannot mean what the option says as the option's default, so
        # the shipped 5 is what must reach the probe.
        backoff_state()
        envZ = dict(env2)
        envZ["UCI_TIMEOUT"] = "0"
        write(status, "1\n", 0o644)
        r = run([sh, hc_path], envZ)
        probed = open(wget_args).read().strip() if os.path.exists(wget_args) else ""
        case("a zero healthcheck_timeout probes with the shipped deadline",
             "-T 5 " in probed and probed.endswith(":20130/health"),
             "probed: %r" % (probed,))
        case("a zero healthcheck_timeout leaves stderr clean",
             r.returncode == 0 and r.stderr.strip() == "",
             "rc %d, stderr %r" % (r.returncode, r.stderr[-200:]))
        backoff_state()
        envB = dict(env2)
        envB["UCI_BACKOFF"] = "99999999999999999999"
        write(status, "1\n", 0o644)
        r = run([sh, hc_path], envB)
        case("an oversized healthcheck_backoff is ignored rather than tested",
             r.returncode == 0 and r.stderr.strip() == ""
             and os.path.exists(wget_args) and not os.path.exists(backoff_file),
             "rc %d, stderr %r, probed %r, marker %r" % (
                 r.returncode, r.stderr[-200:], os.path.exists(wget_args),
                 os.path.exists(backoff_file)))
        # 7i. healthcheck_threshold=0 is not a threshold. The magnitude guard
        # above bounds this read from above only, and 0 clears every test it
        # has: it is one digit, so the length test passes, and the numeric
        # guard sees digits. The restart compare below is `fails -ge
        # THRESHOLD`, so a first failed probe already satisfies it — the
        # restart that needs a run of failures fires on the very first one,
        # and since the restart clears the counter it fires again on the next
        # probe that fails: a healthy gateway restarting once a minute on a
        # box that was never wedged. That is exactly what the comment under
        # the compare rules out ("one is treated as load"), and the LuCI form
        # stores 0 happily — its uinteger datatype accepts 0, and an operator
        # reading `healthcheck = 0` as "watchdog off" types 0 here too. The
        # shipped 3 is the answer, the same way the timeout floor answers 5.
        backoff_state()
        envTH = dict(env2)
        envTH["UCI_THRESHOLD"] = "0"
        write(status, "1\n", 0o644)
        open(restart_log, "w").close()
        r = run([sh, hc_path], envTH)
        got = open(counter).read().strip() if os.path.exists(counter) else None
        case("a zero healthcheck_threshold does not restart on the first failure",
             r.returncode == 0 and open(restart_log).read().strip() == ""
             and got == "1",
             "rc %d, restarted %r, counter %r" % (
                 r.returncode, open(restart_log).read().strip(), got))
        case("a zero healthcheck_threshold leaves stderr clean",
             r.stderr.strip() == "", "stderr: %r" % (r.stderr[-200:],))
        # 7j. a stripped image without logger. The script runs under `set -e`
        # and its `logger -t` calls are unguarded, so on an image whose PATH
        # has no logger the first one exits 127 — after the failure counter is
        # written but before the threshold compare and the restart branch —
        # and the wedge the watchdog exists to catch is never restarted while
        # the death stays invisible (cron discards the mail). The call sites
        # here stay the bare `logger -t` a router resolves through PATH (the
        # harness's retarget() aims them at its own stub), and the run PATH
        # holds every utility the script needs except logger: the stripped
        # image, nothing else.
        backoff_state()
        no_logger_bin = os.path.join(tmp, "bin-no-logger")
        os.makedirs(no_logger_bin, exist_ok=True)
        for tool in ("sed", "head", "date", "cat", "rm", "mkdir", "tail"):
            resolved = shutil.which(tool)
            link = os.path.join(no_logger_bin, tool)
            if resolved and not os.path.exists(link):
                os.symlink(resolved, link)
        for tool in ("uci", "wget"):
            link = os.path.join(no_logger_bin, tool)
            if not os.path.exists(link):
                os.symlink(os.path.join(bindir, tool), link)
        hc_nolog = hc.replace('"%s" -t' % sh_path(logger_stub), "logger -t")
        hc_nolog_path = os.path.join(tmp, "healthcheck-no-logger.sh")
        write(hc_nolog_path, hc_nolog)
        envNL = dict(env2)
        envNL["PATH"] = sh_path(no_logger_bin)
        write(status, "1\n", 0o644)
        open(restart_log, "w").close()
        for _ in range(2):
            r = run([sh, hc_nolog_path], envNL)
        got = open(counter).read().strip() if os.path.exists(counter) else None
        case("a stripped image without logger counts failures instead of dying",
             r.returncode == 0 and got == "2",
             "rc %d, counter %r, stderr %r" % (r.returncode, got,
                                               r.stderr[-200:]))
        r = run([sh, hc_nolog_path], envNL)
        case("a stripped image without logger still restarts the gateway",
             r.returncode == 0 and "x" in open(restart_log).read()
             and not os.path.exists(counter),
             "rc %d, restarted %r, counter %r" % (
                 r.returncode, open(restart_log).read().strip(),
                 os.path.exists(counter)))
        backoff_state()
        # 8. 9router-go-backup and the SQLite WAL.
        #
        # The gateway sets `journal_mode = WAL` (internal/db/client.go), which is
        # persistent in the database header. A process that was killed instead
        # of stopped leaves a non-empty -wal holding committed frames the
        # database file does not, so a copy of the database alone is silently
        # missing the most recent writes; and a -wal left beside a database it
        # does not belong to gets replayed into the restored file. Both
        # directions are exercised here because neither is visible without a
        # router: the failure is a clean exit code and a wrong database.
        #
        # The stub resolves `9router-go.main.data_dir` through a section named
        # `main`, which is the shape it can store (see resolve() in UCI_STUB).
        with open(db, "a") as fh:
            fh.write("main.data_dir=%s\n" % sh_path(data_dir))
        helper_env = dict(env)
        pidfile = os.path.join(tmp, "run", "9router-go.pid")
        os.makedirs(os.path.dirname(pidfile), exist_ok=True)
        state_dir = os.path.join(tmp, "state")
        os.makedirs(state_dir, exist_ok=True)

        # The specific rewrites go FIRST. retarget() has already rewritten
        # /var/run and /etc/init.d/9router-go by the time it returns, so a
        # specific replace placed after it matches nothing — or, worse, matches
        # the tail of the rewritten string and splices an absolute path into
        # the middle of it (verified: PIDFILE=<tmp>/<tmp>/run/pid, a path that
        # never exists). The stop/start rewrite is recorded rather than
        # replaced with `true`: the restart-after-copy line it stands for has
        # no other observable, and the redirections are part of the match
        # because the replacement appends to its own log. The `|| true` is
        # optional: start_service now checks the init's status and only the
        # stop helper still carries the `|| true`, so the start match must
        # not require it.
        def retarget_helper(text):
            text = text.replace("/var/run/9router-go.pid", sh_path(pidfile))
            text = text.replace("/etc/9router-go", sh_path(state_dir))
            text = re.sub(r"/etc/init\.d/9router-go\s+(stop|start)\s*>/dev/null\s*2>&1(?:\s*\|\|\s*true)?",
                          "printf '%s\\\\n' '\\1' >> \"${BK_INITD_LOG:-/dev/null}\"", text)
            text = retarget(text)
            return text

        def peek(path):
            return open(path).read()[:30] if os.path.exists(path) else None

        bk_path = os.path.join(tmp, "9router-go-backup")
        write(bk_path, retarget_helper(open(os.path.join(src, "9router-go-backup")).read()))
        db_file = os.path.join(data_dir, "db", "data.sqlite")
        out = os.path.join(state_dir, "backup", "data.sqlite")
        # a. save carries an uncheckpointed -wal beside the database
        write(db_file, "checkpointed\n", 0o644)
        write(db_file + "-wal", "frames-from-a-killed-process\n", 0o644)
        run([sh, bk_path, "save", out], helper_env, cwd=tmp)
        # 8a0. the retarget order, proven by the path it has to produce.
        # retarget_helper used to apply its specific rewrites AFTER retarget(),
        # which had already rewritten /var/run: the absolute replacement matched
        # the tail of the rewritten string and produced a doubled
        # PIDFILE=<tmp>/<tmp>/run/pid, a path that never exists. service_running
        # then answered 1 forever, was_running was always 0, and the
        # restart-after-copy line never executed in any case. A live pid in the
        # retargeted PIDFILE is the only way to prove the path is the one the
        # script reads.
        bk_log = os.path.join(tmp, "bk-initd.log")
        write(pidfile, "%d\n" % os.getpid(), 0o644)
        env_bk = dict(helper_env)
        env_bk["BK_INITD_LOG"] = bk_log
        run([sh, bk_path, "save", out], env_bk, cwd=tmp)
        calls = open(bk_log).read() if os.path.exists(bk_log) else ""
        case("a live pid restarts the gateway after the copy",
             "start" in calls,
             "init.d calls: %r" % (calls.strip(),))
        if os.path.exists(pidfile):
            os.remove(pidfile)
        # 8a0b. the empty pid file is the window start_service leaves: the
        # init truncates the file before procd spawns and the launcher writes
        # the new pid only after exec, so a gateway that is up can name no
        # pid at all. Liveness read from the pid file alone answers "not
        # running" there: the copy stops the service and the run records
        # only "stop", leaving a gateway down after a backup that reported
        # success. The pid file is a cache; the init script's own verdict is
        # the authority, the same one the healthcheck's stop-gate reads.
        write(pidfile, "", 0o644)
        if os.path.exists(bk_log):
            os.remove(bk_log)
        r = run([sh, bk_path, "save", out], env_bk, cwd=tmp)
        calls = open(bk_log).read() if os.path.exists(bk_log) else ""
        case("an empty pid file still restarts the gateway after the copy",
             r.returncode == 0 and "stop" in calls and "start" in calls,
             "exit %d, init.d calls: %r" % (r.returncode, calls.strip()))
        if os.path.exists(pidfile):
            os.remove(pidfile)
        # The other direction, so the fallback cannot grow into "always
        # running": a gateway the operator stopped is not restarted by a
        # backup, and the only verdict that counts is the init script's own
        # "running".
        env_bk_off = dict(env_bk)
        env_bk_off["INITD_STATUS_OUT"] = "not running"
        write(pidfile, "", 0o644)
        if os.path.exists(bk_log):
            os.remove(bk_log)
        r = run([sh, bk_path, "save", out], env_bk_off, cwd=tmp)
        calls = open(bk_log).read() if os.path.exists(bk_log) else ""
        case("a stopped gateway is not restarted by a backup",
             r.returncode == 0 and "stop" in calls and "start" not in calls,
             "exit %d, init.d calls: %r" % (r.returncode, calls.strip()))
        if os.path.exists(pidfile):
            os.remove(pidfile)
        # 8b. stop_service asks procd for a SIGTERM and the gateway's handler
        # drains: it can still have SQLite open for writes when the copy
        # starts - the exact half-written page the script's header says the
        # stop exists to prevent. An init stub whose stop leaves a live pid
        # for 3s must delay the cp until that pid is gone; the restart is
        # then confirmed, and a gateway that never came back up is a loud
        # failure instead of "saved ..." printed over a gateway left down.
        drain_writer = os.path.join(tmp, "drain-spawn.sh")
        write(drain_writer,
              "#!/bin/sh\nsleep 3 &\necho $! > %s\n" % sh_path(pidfile),
              0o755)
        # The writer exits immediately, so the draining sleep is orphaned and
        # reaped by pid 1: a child this process has not wait()ed on stays a
        # zombie, and kill -0 answers true for a zombie. The writer is spawned
        # without capture, because run()'s pipes make it block on the orphan's
        # inherited fd until the sleep's natural death.
        subprocess.Popen([sh, drain_writer])
        time.sleep(0.3)
        if os.path.exists(bk_log):
            os.remove(bk_log)
        env_bk2 = dict(helper_env)
        env_bk2["BK_INITD_LOG"] = bk_log
        started = time.time()
        r = run([sh, bk_path, "save", out], env_bk2, cwd=tmp)
        elapsed = time.time() - started
        calls = open(bk_log).read() if os.path.exists(bk_log) else ""
        case("a stop that leaves a draining pid delays the copy until it exits",
             elapsed >= 2.5 and os.path.exists(out)
             and "stop" in calls and "start" in calls,
             "elapsed: %.1fs, out: %r, calls: %r" % (
                 elapsed, os.path.exists(out), calls.strip()))
        case("a gateway that did not come back up is a loud failure, not silence",
             r.returncode != 0 and "did not come back up" in r.stderr,
             "rc: %s, stderr: %r" % (r.returncode, r.stderr[-200:]))
        if os.path.exists(pidfile):
            os.remove(pidfile)
        # 8a. one copy at a time. Three entry points reach copy_state — the cron
        # scheduled job, an operator's save, and the LuCI Backup now button —
        # and two interleaved copies on one target write the same file while
        # one deletes the other's -wal, so a committed transaction is dropped
        # from the backup that reported success. The lock is an atomic mkdir
        # (flock is not guaranteed in a stripped image) recording its holder's
        # pid, so a copy killed by kill -9 does not block backups forever.
        lock_dir = os.path.join(state_dir, "backup.lock")
        # A live holder: a pre-existing -wal beside the target is the other
        # run's carried WAL, and the second save must not delete it.
        write(out, "first-copy\n", 0o644)
        write(out + "-wal", "frames-of-the-running-copy\n", 0o644)
        os.makedirs(lock_dir, exist_ok=True)
        write(os.path.join(lock_dir, "pid"), "%d\n" % os.getpid(), 0o644)
        r = run([sh, bk_path, "save", out], helper_env, cwd=tmp)
        case("a second save while one runs backs off and touches nothing",
             r.returncode == 0
             and open(out).read() == "first-copy\n"
             and open(out + "-wal").read() == "frames-of-the-running-copy\n",
             "exit %d, out %r, wal %r" % (r.returncode, open(out).read(),
                                          open(out + "-wal").read()))
        # A stale holder (killed mid-copy) is stolen, not obeyed: a router that
        # lost a backup to a kill -9 must not lose every later backup too.
        os.makedirs(lock_dir, exist_ok=True)
        write(os.path.join(lock_dir, "pid"), "999999\n", 0o644)
        r = run([sh, bk_path, "save", out], helper_env, cwd=tmp)
        case("a stale lock is stolen rather than obeyed",
             r.returncode == 0
             and open(out).read() == "checkpointed\n"
             and not os.path.exists(lock_dir),
             "exit %d, out %r, lock left: %s" % (r.returncode, open(out).read(),
                                                 os.path.exists(lock_dir)))

        # 8g. do_restore is a fourth writer of the live database: it stops the
        # service, deletes $db-wal and moves a different database over it, and
        # it took no lock — so a restore that interleaved with a LuCI 'Backup
        # now' or a cron save deleted the -wal of a copy in flight, dropping
        # committed transactions the backup had already reported saving. It now
        # takes the same lock copy_state does, before anything is staged or
        # deleted; a held lock leaves the live database and its WAL byte-identical.
        # Every fixture do_restore is allowed to move now carries the 16-byte
        # SQLite magic its header check reads.
        sqlite_head = "SQLite format 3\x00"
        write(db_file, "live-database\n", 0o644)
        write(db_file + "-wal", "uncheckpointed-commits\n", 0o644)
        restore_while_locked = os.path.join(tmp, "incoming-restore.sqlite")
        write(restore_while_locked, sqlite_head + "restore-over-a-live-copy\n", 0o644)
        os.makedirs(lock_dir, exist_ok=True)
        write(os.path.join(lock_dir, "pid"), "%d\n" % os.getpid(), 0o644)
        live_db, live_wal = open(db_file).read(), open(db_file + "-wal").read()
        r = run([sh, bk_path, "restore", restore_while_locked], helper_env, cwd=tmp)
        case("a restore while a backup holds the lock changes nothing",
             r.returncode == 0
             and open(db_file).read() == live_db
             and open(db_file + "-wal").read() == live_wal
             and not os.path.exists(db_file + ".before-restore"),
             "exit %d, db %r, wal %r" % (
                 r.returncode, open(db_file).read(),
                 open(db_file + "-wal").read() if os.path.exists(db_file + "-wal") else None))
        # The in-flight copy is finished by the time the next case runs: put the
        # database and its -wal back the way the next case's own setup leaves
        # them, and drop any rollback the restore under test may have written.
        shutil.rmtree(lock_dir, ignore_errors=True)
        write(db_file, "checkpointed\n", 0o644)
        write(db_file + "-wal", "frames-from-a-killed-process\n", 0o644)
        for rollback in (db_file + ".before-restore", db_file + ".before-restore.1"):
            if os.path.exists(rollback):
                os.remove(rollback)

        case("save carries an uncheckpointed -wal",
             os.path.exists(out + "-wal")
             and open(out + "-wal").read() == "frames-from-a-killed-process\n",
             "wal: %r" % (os.path.exists(out + "-wal"),))
        # 8a'. the lock's mkdir-to-printf window. mkdir publishes the lock,
        # but the holder's pid is written after it, so a second run in that
        # window reads an empty pid file, calls the pid dead and steals a
        # live lock — two copies then interleave on one target and the
        # loser's EXIT trap removes the winner's lock. The docs promise the
        # lock records its holder's pid: a missing or empty pid file is an
        # unnamed live holder, and the answer is to back off, exit 0, and
        # leave the target and the lock untouched for the holder that is
        # still writing its pid.
        os.makedirs(lock_dir)
        write(out, "target-of-the-running-copy\n", 0o644)
        write(out + "-wal", "frames-of-the-running-copy\n", 0o644)
        r = run([sh, bk_path, "save", out], helper_env, cwd=tmp)
        case("a lock with no pid file backs off and touches nothing",
             r.returncode == 0
             and open(out).read() == "target-of-the-running-copy\n"
             and open(out + "-wal").read() == "frames-of-the-running-copy\n"
             and os.path.isdir(lock_dir)
             and "not starting" in r.stderr,
             "exit %d, out %r, wal %r, lock left: %r, stderr %r" % (
                 r.returncode, open(out).read(), open(out + "-wal").read(),
                 os.path.isdir(lock_dir), r.stderr[-200:]))
        # The holder owns that lock; clear it so the cases below still reach
        # the copy path.
        shutil.rmtree(lock_dir, ignore_errors=True)
        # b. save does not leave a -wal from an earlier backup behind
        os.remove(db_file + "-wal")
        run([sh, bk_path, "save", out], helper_env, cwd=tmp)
        case("save drops a stale backup -wal", not os.path.exists(out + "-wal"),
             "stale -wal still present")
        # b2. the uploads archive is the same staleness with the other sibling:
        # restore extracts <in>.uploads.tar beside whatever database it wrote,
        # so an archive left by an earlier save restores media the operator has
        # since deleted. The -wal case above is the shape; this is the same
        # rule for the media pair.
        uploads = os.path.join(data_dir, "uploads")
        os.makedirs(uploads, exist_ok=True)
        write(os.path.join(uploads, "logo.png"), "png-bytes\n", 0o644)
        run([sh, bk_path, "save", out], helper_env, cwd=tmp)
        arch = out + ".uploads.tar"
        case("save writes the uploads archive beside the database",
             os.path.exists(arch), "archive missing after a save with media")
        os.remove(os.path.join(uploads, "logo.png"))
        run([sh, bk_path, "save", out], helper_env, cwd=tmp)
        case("save drops a stale uploads archive",
             not os.path.exists(arch),
             "stale archive still present after the media was removed")
        # The save verb answers usage for arguments it cannot use: do_save
        # writes to $1 and would silently drop anything after it, so a stray
        # second argument is an operator error the helper must name instead
        # of ignoring — the same refusal every other verb in the file makes.
        stray_out = os.path.join(tmp, "stray-target.sqlite")
        r = run([sh, bk_path, "save", stray_out, "stray-extra"], helper_env, cwd=tmp)
        case("save refuses a second argument and names the usage",
             r.returncode == 1
             and "usage" in r.stderr and "save [file]" in r.stderr
             and not os.path.exists(stray_out),
             "exit %d, stderr %r, target written: %s" % (
                 r.returncode, r.stderr[-200:], os.path.exists(stray_out)))
        # c. restore drops the -wal and -shm of the database it replaces.
        write(db_file, "previous-database\n", 0o644)
        write(db_file + "-wal", "frames-for-the-previous-database\n", 0o644)
        write(db_file + "-shm", "shared-memory-index\n", 0o644)
        incoming = os.path.join(tmp, "incoming.sqlite")
        write(incoming, sqlite_head + "restored-database\n", 0o644)
        run([sh, bk_path, "restore", incoming], helper_env, cwd=tmp)
        case("restore drops the replaced database's -wal and -shm",
             not os.path.exists(db_file + "-wal") and not os.path.exists(db_file + "-shm"),
             "wal=%r shm=%r" % (os.path.exists(db_file + "-wal"),
                                os.path.exists(db_file + "-shm")))
        case("restore writes the incoming database",
             open(db_file).read() == sqlite_head + "restored-database\n",
             "db: %r" % (open(db_file).read()[:40],))
        case("restore keeps the replaced database for rollback",
             os.path.exists(db_file + ".before-restore"),
             "no .before-restore file")
        # c2. a SECOND restore must not destroy the way back to the state before
        # the first one. The rollback was written to a fixed name, so restoring
        # twice in a row overwrote it with the second restore's previous state
        # and the only escape left was the state the operator had already
        # rejected. The operator who restored the wrong backup and then restored
        # another wrong one needs both way-backs, and a router's flash is the
        # reason the chain is capped rather than unbounded.
        incoming2 = os.path.join(tmp, "incoming2.sqlite")
        write(incoming2, sqlite_head + "second-restore\n", 0o644)
        run([sh, bk_path, "restore", incoming2], helper_env, cwd=tmp)
        roll1 = db_file + ".before-restore"
        roll2 = db_file + ".before-restore.1"
        case("a second restore rotates the rollback instead of overwriting it",
             os.path.exists(roll1) and open(roll1).read() == sqlite_head + "restored-database\n"
             and os.path.exists(roll2) and open(roll2).read() == "previous-database\n",
             "rollback=%r older=%r" % (peek(roll1), peek(roll2)))
        # and a third restore drops the oldest generation rather than growing
        # without bound on a router's flash.
        incoming3 = os.path.join(tmp, "incoming3.sqlite")
        write(incoming3, sqlite_head + "third-restore\n", 0o644)
        run([sh, bk_path, "restore", incoming3], helper_env, cwd=tmp)
        case("a third restore keeps two generations, not three",
             peek(roll1) == (sqlite_head + "second-restore\n")[:30]
             and peek(roll2) == (sqlite_head + "restored-database\n")[:30]
             and not os.path.exists(db_file + ".before-restore.2"),
             "rollback=%r older=%r extra=%r" % (
                 peek(roll1), peek(roll2),
                 os.path.exists(db_file + ".before-restore.2")))
        # d. restore puts a saved -wal back beside the database
        write(incoming + "-wal", "frames-from-the-backup\n", 0o644)
        run([sh, bk_path, "restore", incoming], helper_env, cwd=tmp)
        # 8d. the failing-uci read. `set -e` is active at the top of the helper,
        # so a failing `uci -q get 9router-go.main.data_dir` — the real command's
        # answer when the option or the config file is absent — aborted at the
        # assignment, and the `${data_dir:-…}` default on the next line never
        # ran. save, scheduled, restore and list then all exit 1 with no output
        # and write nothing: a backup that silently does not happen, on exactly
        # the fresh-install or hand-edited-config box most likely to be missing
        # the option. The healthcheck reads the same options with `|| echo <dflt>`
        # and has the case for it above; the helper now does too.
        #
        # The failing stub goes in its own directory, never over the harness's
        # own `uci`: a shared stub clobbered and then removed would break every
        # later case that runs postinst.
        uci_fail_dir = os.path.join(tmp, "uci-fail")
        os.makedirs(uci_fail_dir, exist_ok=True)
        write(os.path.join(uci_fail_dir, "uci"),
              "#!/bin/sh\nexit 1\n", 0o755)
        # retarget() rewrites `uci -q ` to the harness stub's ABSOLUTE path, so a
        # PATH prepend never reaches it. Retarget a second copy of the helper
        # whose uci is the failing stub instead - the same command, answering the
        # way the real one does when the option or the config is absent.
        bk_fail = os.path.join(tmp, "9router-go-backup-failing-uci.sh")
        fail_uci = os.path.join(uci_fail_dir, "uci")
        # Retarget FIRST, then swap the stub path: retarget is what turns
        # `uci -q ` into the stub's absolute path, so a replace on the raw text
        # matches nothing and the failing stub is never called.
        write(bk_fail, retarget_helper(open(os.path.join(src, "9router-go-backup")).read()
                                      ).replace(sh_path(uci), sh_path(fail_uci))
                                       .replace("/opt/9router", sh_path(data_dir)),
              0o755)
        backup_dir = os.path.join(state_dir, "backup")
        before = len(os.listdir(backup_dir)) if os.path.isdir(backup_dir) else 0
        r = run([sh, bk_fail, "save"], helper_env, cwd=tmp)
        after = len(os.listdir(backup_dir)) if os.path.isdir(backup_dir) else 0
        case("a failing uci read does not abort the backup helper",
             r.returncode == 0 and after > before,
             "exit %d, stderr %r, files %d -> %d" % (
                 r.returncode, r.stderr[-200:], before, after))
        os.remove(os.path.join(uci_fail_dir, "uci"))

        case("restore brings a saved -wal back",
             os.path.exists(db_file + "-wal")
             and open(db_file + "-wal").read() == "frames-from-the-backup\n",
             "wal: %r" % (os.path.exists(db_file + "-wal"),))
        # 8f. A restore that runs out of disk space part-way. The script's
        # `rm -f "$db-wal"` used to sit above the rollback copy, so a copy that
        # died under `set -e` had already destroyed the WAL's committed
        # transactions, skipped the failure message, and left a running gateway
        # down. Now the incoming file is staged first, so the failure lands on
        # `.tmp` and both the database and its WAL are exactly as they were.
        # The stub is the same one 8e' uses: cp dies on a full disk by
        # truncating its target to zero bytes and exiting non-zero.
        write(db_file, "checkpointed\n", 0o644)
        write(db_file + "-wal", "uncheckpointed-commits\n", 0o644)
        restore_cp = os.path.join(tmp, "cp-fails-restore")
        write(restore_cp,
              '#!/bin/sh\n# The failure `ulimit -f 0` produces: the target exists'
              ' at zero bytes and the\n# exit status is nonzero.\n'
              ': > "$2" 2>/dev/null || true\n'
              'echo "cp: writing \'$2\': No space left on device" >&2\n'
              'exit 1\n', 0o755)
        rf = os.path.join(tmp, "9router-go-backup-failing-restore")
        write(rf, retarget_helper(open(os.path.join(src, "9router-go-backup")).read())
              .replace("cp -f ", '"%s" ' % sh_path(restore_cp)))
        r = run([sh, rf, "restore", incoming], helper_env, cwd=tmp)
        # Three claims, and the third is the one that matters: the script said
        # so (exit non-zero is not enough - `set -e` alone produced that while
        # losing data), the live database and its WAL are untouched, and the
        # staged name is not left behind for a later restore to accept.
        wal_after = open(db_file + "-wal").read() if os.path.exists(db_file + "-wal") else None
        case("a failing restore keeps the live database and its WAL",
             r.returncode != 0
             and open(db_file).read() == "checkpointed\n"
             and wal_after == "uncheckpointed-commits\n"
             and not os.path.exists(db_file + ".tmp"),
             "exit %d, db %r, wal %r, tmp left %s" % (
                 r.returncode, open(db_file).read(), wal_after,
                 os.path.exists(db_file + ".tmp")))
        os.remove(restore_cp)
        # And the failed restore reported itself, rather than dying silently at
        # the rollback copy the way it used to.
        case("a failing restore says it failed",
             "restore from %s failed" % incoming in r.stderr
             or "not applied" in r.stderr,
             "stderr: %r" % (r.stderr[-200:],))
        # A good restore still works after the failure, over the same database:
        # the fix stages and moves, so the `.tmp` name must not wedge the path.
        r = run([sh, bk_path, "restore", incoming], helper_env, cwd=tmp)
        case("a good restore still lands after the failed one",
             r.returncode == 0 and open(db_file).read() == sqlite_head + "restored-database\n",
             "exit %d, db %r" % (r.returncode, open(db_file).read()))
        # 8h. the undo rotation runs after the undo copy, not before. The
        # rotation used to delete <db>.before-restore.1, rename
        # <db>.before-restore to .1 and only then copy the replaced database
        # to <db>.before-restore; when that copy failed (a full disk) the
        # restore was not applied and both undo generations were already
        # gone — the operator who restored the wrong backup and hit a full
        # disk lost the way back. The staged .new name is what fails now, so
        # a failed undo copy leaves both generations exactly as they were.
        write(db_file, "live-database\n", 0o644)
        write(db_file + ".before-restore", "previous-undo\n", 0o644)
        write(db_file + ".before-restore.1", "oldest-undo\n", 0o644)
        for stale in (db_file + "-wal", db_file + "-shm",
                      db_file + ".before-restore-wal",
                      db_file + ".before-restore.1-wal",
                      db_file + ".before-restore.new",
                      db_file + ".before-restore.new-wal"):
            if os.path.exists(stale):
                os.remove(stale)
        undo_cp = os.path.join(tmp, "cp-fails-undo")
        write(undo_cp,
              '#!/bin/sh\n'
              '# Fail ONLY the undo copy; every other cp is the real one.\n'
              'case "$2" in\n'
              '  *.before-restore|*.before-restore.new)\n'
              '    echo "cp: writing \'$2\': No space left on device" >&2\n'
              '    exit 1 ;;\n'
              'esac\n'
              'exec cp -f "$@"\n', 0o755)
        rf = os.path.join(tmp, "9router-go-backup-failing-undo")
        write(rf, retarget_helper(open(os.path.join(src, "9router-go-backup")).read())
              .replace("cp -f ", '"%s" ' % sh_path(undo_cp)))
        r = run([sh, rf, "restore", incoming], helper_env, cwd=tmp)
        roll1 = db_file + ".before-restore"
        roll2 = db_file + ".before-restore.1"
        case("a failed undo copy keeps both undo generations",
             r.returncode != 0
             and open(db_file).read() == "live-database\n"
             and peek(roll1) == "previous-undo\n"
             and peek(roll2) == "oldest-undo\n",
             "exit %d, db %r, undo %r, undo.1 %r" % (
                 r.returncode, open(db_file).read(), peek(roll1), peek(roll2)))
        case("a failed undo copy says the restore was not applied",
             "not applied" in r.stderr,
             "stderr: %r" % (r.stderr[-200:],))
        r = run([sh, bk_path, "restore", incoming2], helper_env, cwd=tmp)
        case("a good restore still rotates after the failed undo copy",
             r.returncode == 0 and peek(db_file) == (sqlite_head + "second-restore\n")[:30]
             and peek(roll1) == "live-database\n"
             and peek(roll2) == "previous-undo\n",
             "exit %d, db %r, undo %r, undo.1 %r" % (
                 r.returncode, peek(db_file), peek(roll1), peek(roll2)))
        os.remove(undo_cp)
        # 8i. only existence was checked, and a zero-byte file is exactly what a
        # copy that ran out of disk leaves behind: restore moved it over the
        # live database, exited 0 and printed 'restored' — the running gateway
        # left on an empty database with nothing anywhere saying so. The
        # incoming file must have bytes before anything is staged over the live
        # one.
        write(db_file, "good-live-database\n", 0o644)
        empty_backup = os.path.join(tmp, "empty-backup.sqlite")
        write(empty_backup, "", 0o644)
        r = run([sh, bk_path, "restore", empty_backup], helper_env, cwd=tmp)
        case("a zero-byte backup leaves the live database alone",
             r.returncode != 0
             and open(db_file).read() == "good-live-database\n"
             and not os.path.exists(db_file + ".tmp")
             and "is empty, not restoring" in r.stderr,
             "exit %d, db %r, stderr %r" % (r.returncode, open(db_file).read(),
                                            r.stderr[-120:]))
        # 8j. bytes without identity: any non-empty file whose first 16 bytes
        # are not the SQLite magic — a truncated download, a copy of some
        # other file, a text file an operator pointed at — used to be staged
        # over the live database and 'restored' with exit 0, leaving the
        # gateway on a database it cannot open. The header check is the
        # sibling of the zero-byte refusal above, and runs before the lock so
        # nothing is staged or deleted first.
        write(db_file, "good-live-database\n", 0o644)
        write(db_file + "-wal", "live-uncheckpointed\n", 0o644)
        text_backup = os.path.join(tmp, "not-a-database.sqlite")
        write(text_backup, "a text file is not a database\n", 0o644)
        r = run([sh, bk_path, "restore", text_backup], helper_env, cwd=tmp)
        case("a backup without the SQLite magic is refused, naming the file",
             r.returncode != 0
             and text_of(db_file) == "good-live-database\n"
             and text_of(db_file + "-wal") == "live-uncheckpointed\n"
             and not os.path.exists(db_file + ".tmp")
             and "not a SQLite database" in r.stderr and text_backup in r.stderr,
             "exit %d, db %r, wal %r, stderr %r" % (
                 r.returncode, text_of(db_file), text_of(db_file + "-wal"),
                 r.stderr[-120:]))
        os.remove(restore_cp) if os.path.exists(restore_cp) else None
        # 8e. the scheduled path: one timestamped copy per cron run, then the
        # prune. The copy must be identical in behaviour to `save` (stop, WAL,
        # uploads), because a backup nobody verified restoring is a story, not
        # a backup. The prune must keep the NEWEST copies — a rotation that
        # deletes the wrong end destroys the only recent copy.
        write(db_file, "checkpointed\n", 0o644)
        if os.path.exists(db_file + "-wal"):
            os.remove(db_file + "-wal")
        backup_dir = os.path.dirname(out)

        def set_uci_option(name, value):
            # Rewrite one option in the stub's db without duplicating the row:
            # the stub answers a get with the FIRST match, so an append-based
            # override would leave the earlier value winning.
            rows = [l.rstrip("\n") for l in open(db) if l.strip()]
            rows = [l for l in rows if not l.startswith("main.%s=" % name)]
            rows.append("main.%s=%s" % (name, value))
            with open(db, "w") as fh:
                for l in rows:
                    fh.write(l + "\n")

        run([sh, bk_path, "scheduled"], helper_env, cwd=tmp)
        scheduled = sorted(
            p for p in os.listdir(backup_dir)
            if p.startswith("data-") and p.endswith(".sqlite")
        )
        case("scheduled writes a timestamped copy",
             len(scheduled) == 1
             and open(os.path.join(backup_dir, scheduled[0])).read() == "checkpointed\n",
             "files: %r" % (scheduled,))
        # The timestamp is minute-resolution, so a second run inside the same
        # minute overwrites the same file rather than stacking a duplicate.
        run([sh, bk_path, "scheduled"], helper_env, cwd=tmp)
        scheduled = sorted(
            p for p in os.listdir(backup_dir)
            if p.startswith("data-") and p.endswith(".sqlite")
        )
        case("a second scheduled run in the same minute keeps one copy",
             len(scheduled) == 1, "files: %r" % (scheduled,))
        # 8j. do_list is the only verb in the helper with no harness case: the
        # block above drives save, scheduled, prune and restore, so a
        # regression that breaks `list` — a missing BACKUP_DIR guard, an ls
        # that fails under `set -e`, or the verb dropped from the dispatch —
        # ships with every case green. The verb an operator reaches for first
        # ("what backups do I have?") is the one nothing asserts.
        # On a fresh install /etc/9router-go is not created until the first
        # save, so BACKUP_DIR does not exist: `list` must print its no-backups
        # line and exit 0 rather than an ls error under set -e. Its own state
        # directory, retargeted to a path that was never written to.
        empty_state = os.path.join(tmp, "state-empty")
        bk_empty = os.path.join(tmp, "9router-go-backup-empty")
        write(bk_empty,
              retarget_helper(open(os.path.join(src, "9router-go-backup")).read()
                              ).replace(sh_path(state_dir), sh_path(empty_state)))
        r = run([sh, bk_empty, "list"], helper_env, cwd=tmp)
        case("list on an empty state prints the no-backups line and exits 0",
             r.returncode == 0
             and "no backups in" in r.stdout
             and r.stderr.strip() == "",
             "exit %d, stdout %r, stderr %r" % (r.returncode, r.stdout[-200:],
                                                r.stderr[-200:]))
        # The other direction: after a save, `list` names the file the copy
        # wrote — the operator's answer to "restore from what?". The copy is
        # made here rather than inherited, so the case asserts its own setup.
        run([sh, bk_path, "save", out], helper_env, cwd=tmp)
        r = run([sh, bk_path, "list"], helper_env, cwd=tmp)
        case("list after a save names the file the copy wrote",
             r.returncode == 0 and os.path.basename(out) in r.stdout,
             "exit %d, stdout %r" % (r.returncode, r.stdout[-200:]))
        # 8e'. a copy that fails part-way must not leave a file at the final
        # name. do_scheduled names the target before the copy, so a straight
        # cp that dies on a full disk leaves data-<stamp>.sqlite as a 0-byte
        # file: do_prune counts every data-*.sqlite it finds, so it occupies a
        # backup_keep slot while the disk stays full and the rotation deletes a
        # good copy to keep a broken one - and do_restore accepts any existing
        # file, so restoring that one reports success over a truncated
        # database. The staged-temp-then-move pattern (postinst's runtime copy)
        # is what keeps the name clean.
        failing_cp = os.path.join(tmp, "cp-fails")
        write(failing_cp, '#!/bin/sh\n# The failure `ulimit -f 0` produces: the target exists at zero bytes and\n# the exit status is nonzero.\n: > "$2" 2>/dev/null || true\necho "cp: writing \'$2\': No space left on device" >&2\nexit 1\n', 0o755)
        os.chmod(failing_cp, 0o755)
        fail_path = os.path.join(tmp, "9router-go-backup-failing")
        write(fail_path,
              retarget_helper(open(os.path.join(src, "9router-go-backup")).read())
              .replace("cp -f ", '"%s" ' % sh_path(failing_cp)))
        # The minute-resolution stamp means the failing run lands on the same
        # name as the copy the earlier successful case wrote, so the baseline is
        # what is on disk before it, not an empty directory.
        before = sorted(p for p in os.listdir(backup_dir) if p.startswith("data-"))
        r = run([sh, fail_path, "scheduled"], helper_env, cwd=tmp)
        left = sorted(p for p in os.listdir(backup_dir) if p.startswith("data-"))
        # The name alone is not the proof: the failed run lands in the same
        # minute as the copy the earlier case wrote, so a straight cp would
        # truncate that very file to zero bytes and keep its name. The claim is
        # that no file is left partial — which means size, not just the name.
        def partial(paths):
            return [f for f in paths
                    if f.endswith(".sqlite")
                    and os.path.getsize(os.path.join(backup_dir, f)) == 0]

        case("a failed copy leaves no partial file at the scheduled name",
             r.returncode != 0 and not partial(left)
             and not any(f.endswith(".tmp") for f in left),
             "exit %d, files: %r, partial: %r" % (r.returncode, left, partial(left)))
        # And the rotation still sees only good copies afterwards: a real copy
        # on the same path, then a prune, must behave as if the failed run never
        # happened - one .sqlite added, nothing partial left behind.
        run([sh, bk_path, "scheduled"], helper_env, cwd=tmp)
        after_real = sorted(p for p in os.listdir(backup_dir) if p.startswith("data-"))
        pr = run([sh, bk_path, "prune"], helper_env, cwd=tmp)
        good = sorted(p for p in os.listdir(backup_dir) if p.startswith("data-"))
        # The minute-resolution stamp means the real run may overwrite in
        # place, so the count is not the claim: nothing partial is left behind
        # and every copy on disk is a whole database. A 0-byte file at the
        # scheduled name is the defect, and it is what prune would have counted
        # and restore would have accepted.
        empties = [f for f in good if f.endswith(".sqlite")
                   and os.path.getsize(os.path.join(backup_dir, f)) == 0]
        case("a failed run leaves no partial copy in the rotation",
             not any(f.endswith(".tmp") for f in good) and not empties,
             "files: %r, empties: %r" % (good, empties))
        # The prune cases below own the directory from here: the live copy is
        # removed so the rotation is asserted against a known set of names,
        # and the stub db carries no backup_keep yet, which is the default-7
        # path an upgraded config takes. Guarded, so a script without the
        # `scheduled` subcommand fails the cases below instead of aborting
        # the run here.
        if scheduled:
            os.remove(os.path.join(backup_dir, scheduled[0]))
        # prune with the keep option absent keeps the default 7, and with it
        # set keeps exactly the newest N, deleting the -wal and uploads
        # siblings of every copy it removes. The manual `save` target must
        # never be touched: the glob cannot match it, and that is the only
        # thing keeping the operator's own named copy alive across a rotation.
        write(out, "manual-save-target\n", 0o644)
        for day in range(1, 10):
            stem = os.path.join(backup_dir, "data-2020010%d-0300.sqlite" % day)
            write(stem, "copy-%d\n" % day, 0o644)
            write(stem + "-wal", "wal-%d\n" % day, 0o644)
            write(stem + ".uploads.tar", "", 0o644)
        run([sh, bk_path, "prune"], helper_env, cwd=tmp)
        left = sorted(p for p in os.listdir(backup_dir) if p.startswith("data-"))
        case("prune with no keep option keeps the default 7",
             left == sorted(
                 "data-2020010%d-0300.sqlite%s" % (d, suffix)
                 for d in range(3, 10)
                 for suffix in ("", "-wal", ".uploads.tar")
             ),
             "left: %r" % (left,))
        case("prune never touches the manual save target",
             os.path.exists(out) and open(out).read() == "manual-save-target\n",
             "manual target: %r" % (open(out).read() if os.path.exists(out) else None,))
        set_uci_option("backup_keep", "2")
        run([sh, bk_path, "prune"], helper_env, cwd=tmp)
        left = sorted(p for p in os.listdir(backup_dir) if p.startswith("data-"))
        case("prune keeps exactly backup_keep newest copies",
             left == sorted(
                 "data-2020010%d-0300.sqlite%s" % (d, suffix)
                 for d in (8, 9)
                 for suffix in ("", "-wal", ".uploads.tar")
             ),
             "left: %r" % (left,))
        # A malformed keep value is ignored like every other numeric guard in
        # the package: rotation must not stop, and it must not delete
        # everything either.
        set_uci_option("backup_keep", "lots")
        r = run([sh, bk_path, "prune"], helper_env, cwd=tmp)
        left = sorted(p for p in os.listdir(backup_dir) if p.startswith("data-"))
        case("a malformed backup_keep falls back to the default",
             r.returncode == 0 and len(left) == 6,
             "exit %d, left %d" % (r.returncode, len(left)))
        # A zero-padded keep is octal arithmetic: `08` is not valid octal, and
        # under set -e the prune dies mid-rotation with the new copy already
        # written — from that day on every scheduled run adds a copy and
        # nothing is pruned until the flash fills.
        set_uci_option("backup_keep", "08")
        r = run([sh, bk_path, "prune"], helper_env, cwd=tmp)
        left = sorted(p for p in os.listdir(backup_dir) if p.startswith("data-"))
        # The fixture holds two copies, so a padded keep of 8 or 10 prunes
        # nothing either way — the discriminator is the exit code, which the
        # octal arithmetic turns nonzero under set -e.
        case("a zero-padded backup_keep prunes the same as its decimal value",
             r.returncode == 0 and len(left) == 6,
             "exit %d, left %d" % (r.returncode, len(left)))
        set_uci_option("backup_keep", "010")
        run([sh, bk_path, "prune"], helper_env, cwd=tmp)
        left = sorted(p for p in os.listdir(backup_dir) if p.startswith("data-"))
        case("a padded backup_keep of ten prunes without an arithmetic error",
             r.returncode == 0 and len(left) == 6,
             "exit %d, left %d" % (r.returncode, len(left)))
        # A keep of zero would delete every copy, so it is clamped to one:
        # the operator asked for a rotation, not for no backups at all.
        set_uci_option("backup_keep", "0")
        run([sh, bk_path, "prune"], helper_env, cwd=tmp)
        left = sorted(p for p in os.listdir(backup_dir) if p.startswith("data-"))
        case("a zero backup_keep is clamped to one",
             left == sorted(
                 "data-20200109-0300.sqlite%s" % suffix
                 for suffix in ("", "-wal", ".uploads.tar")
             ),
             "left: %r" % (left,))
        # The magnitude gap the port read and the healthcheck's own port read
        # were fixed for, one option down: `[ "$keep" -lt 1 ]` parses its
        # operands as integers, so a 20-digit backup_keep fails the test with
        # "integer expected" instead of answering and keeps its 20-digit value.
        # The `-le 0` early return below then never fires, because busybox
        # arithmetic wraps `total - keep` to a positive number, and the
        # rotation deletes every scheduled copy - the operator asked for a
        # rotation and gets none, with the newest backup gone. The magnitude
        # bound goes in before the range test, like mem_limit and nofile_limit.
        for btime in ("99999999999999999999", "18446744073709551615",
                      "9223372036854775807", "2147483648"):
            set_uci_option("backup_keep", btime)
            # Re-add three copies the rotation would delete if the clamp does
            # not run: a failed prune removes every scheduled copy, so the
            # three files below are the whole defect expressed on disk.
            day_dir = os.path.join(backup_dir, "data-2020010%d-0300.sqlite")
            fresh = set()
            for day in range(1, 4):
                p = day_dir % day
                if not os.path.exists(p):
                    write(p, "copy-%d\n" % day, 0o644)
                    fresh.add(os.path.basename(p))
            r = run([sh, bk_path, "prune"], helper_env, cwd=tmp)
            left2 = set(os.listdir(backup_dir))
            case("an oversized backup_keep (%s) keeps every scheduled copy" % btime,
                 not (fresh - left2) and r.returncode == 0,
                 "missing: %r, exit %d, stderr %r" % (sorted(fresh - left2), r.returncode, r.stderr[-200:]))
            case("an oversized backup_keep (%s) leaves stderr clean" % btime,
                 r.stderr.strip() == "",
                 "stderr: %r" % (r.stderr[-200:],))
        # 8e''. the rotation can only name the stamp do_scheduled writes. The
        # data-*.sqlite glob also matched an operator's own save inside
        # $BACKUP_DIR - an annual data-1999-annual.sqlite, a keep-forever copy
        # - which then took one of the backup_keep slots and was deleted by the
        # rotation, the opposite of the documented "never pruned" promise. The
        # promise only ever covered the default manual target (data.sqlite,
        # which lives outside $BACKUP_DIR); a save beside the scheduled copies
        # is the same promise, so the glob names the fixed-width stamp instead.
        set_uci_option("backup_keep", "7")
        for name in os.listdir(backup_dir):
            if name.startswith("data-"):
                os.remove(os.path.join(backup_dir, name))
        for day in range(1, 9):
            write(os.path.join(backup_dir, "data-2020020%d-0300.sqlite" % day),
                  "copy-%d\n" % day, 0o644)
        for name in ("data-1999-annual.sqlite", "data-keep-forever.sqlite"):
            write(os.path.join(backup_dir, name),
                  "operator-%s\n" % name, 0o644)
        run([sh, bk_path, "prune"], helper_env, cwd=tmp)
        left = sorted(os.listdir(backup_dir))
        scheduled = [f for f in left
                     if re.match(r"data-[0-9]{8}-[0-9]{4}\.sqlite$", f)]
        case("an operator save inside the backup dir survives the rotation",
             "data-1999-annual.sqlite" in left
             and "data-keep-forever.sqlite" in left
             and len(scheduled) == 7,
             "left: %r" % (left,))
        # 8k. the lock is released on EXIT only. The INT TERM arm ran the same
        # handler as EXIT — `rm -rf "$lock"` with no exit — so a SIGTERM during
        # the copy dropped the lock while the copy was still writing and the
        # script then carried on to print "saved ..." and exit 0: a cron run or
        # the LuCI Backup now button that started in that window took the same
        # target with two writers, the exact corruption the lock exists to
        # prevent, and the operator was told the interrupted copy had succeeded.
        # A signal now ends the run (`exit 1`), with the removal kept on EXIT,
        # so the lock is held until the process is gone and the answer is
        # non-zero.
        lingering_cp = os.path.join(tmp, "cp-lingers")
        write(lingering_cp,
              '#!/bin/sh\n# A copy that takes 3s, so the signal lands mid-copy.\n'
              'sleep 3\n'
              'exec cp -f "$@"\n', 0o755)
        signal_out = os.path.join(tmp, "signal-target.sqlite")
        write(db_file, "checkpointed\n", 0o644)
        for sibling in (db_file + "-wal", db_file + "-shm"):
            if os.path.exists(sibling):
                os.remove(sibling)
        # No pid file: was_running is 0, so the drain wait and the restart after
        # the copy stay out of this case's timing.
        if os.path.exists(pidfile):
            os.remove(pidfile)
        bk_signal = os.path.join(tmp, "9router-go-backup-signal")
        write(bk_signal,
              retarget_helper(open(os.path.join(src, "9router-go-backup")).read())
              .replace("cp -f ", '"%s" ' % sh_path(lingering_cp)))
        proc = subprocess.Popen([sh, bk_signal, "save", signal_out],
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                text=True, cwd=tmp, env=helper_env)
        # POSIX defers a trap until the command it interrupted has completed, so
        # the 0.6s mark sits inside the stub's sleep on every shell this suite
        # and the VM job run under.
        time.sleep(0.6)
        os.kill(proc.pid, signal.SIGTERM)
        case("a signalled copy holds the lock until the copy finishes",
             os.path.isdir(lock_dir),
             "lock removed mid-copy: %s" % (not os.path.isdir(lock_dir),))
        out_signal, err_signal = proc.communicate(timeout=60)
        case("a SIGTERM during the copy answers non-zero and prints no saved line",
             proc.returncode != 0 and "saved" not in out_signal,
             "exit %d, stdout %r, stderr %r" % (
                 proc.returncode, out_signal[-200:], err_signal[-200:]))
        # The removal is kept on EXIT, so the signalled run still frees the
        # lock: a signal must not cost every later backup its turn.
        case("a signalled copy still releases the lock once the process is gone",
             not os.path.isdir(lock_dir),
             "lock left: %s" % (os.path.isdir(lock_dir),))
        shutil.rmtree(lock_dir, ignore_errors=True)
        # 8l. data_dir with a trailing slash: postinst strips every trailing
        # slash before recording the keep pair, but the helper read the option
        # verbatim, so the db it copied from was <dir>//db/data.sqlite and the
        # uploads path it archived was <dir>//uploads — both printed in the
        # refusal and the WAL/media lines, neither matching the stripped keep
        # pair. The helper now strips the same way. One run per shape: the db
        # absent (the refusal names the path) and the db, WAL and uploads
        # present (the WAL line and the media refusal name it; tar is stubbed
        # to fail so the media branch prints the path it could not archive).
        slash_dir = os.path.join(tmp, "data-slash")
        os.makedirs(slash_dir, exist_ok=True)
        saved_rows = text_of(db) or ""
        write(db, "main.data_dir=%s/\n" % sh_path(slash_dir), 0o644)
        env_slash = dict(helper_env)
        env_slash["INITD_STATUS_OUT"] = "not running"
        slash_out_a = os.path.join(state_dir, "backup", "slash-a.sqlite")
        r = run([sh, bk_path, "save", slash_out_a], env_slash, cwd=tmp)
        case("a trailing-slash data_dir refuses at the stripped db path",
             r.returncode != 0 and "no database at" in r.stderr
             and "//" not in r.stderr
             and (sh_path(slash_dir) + "/db/data.sqlite") in r.stderr,
             "exit %d, stderr %r" % (r.returncode, r.stderr[-300:]))
        os.makedirs(os.path.join(slash_dir, "db"), exist_ok=True)
        write(os.path.join(slash_dir, "db", "data.sqlite"),
              "checkpointed\n", 0o644)
        write(os.path.join(slash_dir, "db", "data.sqlite-wal"),
              "frames\n", 0o644)
        os.makedirs(os.path.join(slash_dir, "uploads"), exist_ok=True)
        write(os.path.join(slash_dir, "uploads", "logo.png"), "media\n", 0o644)
        fail_tar_dir = os.path.join(tmp, "tar-fail-bin")
        os.makedirs(fail_tar_dir, exist_ok=True)
        write(os.path.join(fail_tar_dir, "tar"), "#!/bin/sh\nexit 1\n", 0o755)
        env_slash_b = dict(env_slash)
        env_slash_b["PATH"] = (fail_tar_dir + os.pathsep
                               + env_slash.get("PATH", ""))
        slash_out_b = os.path.join(state_dir, "backup", "slash-b.sqlite")
        r = run([sh, bk_path, "save", slash_out_b], env_slash_b, cwd=tmp)
        case("a trailing-slash data_dir carries the WAL and refuses the media "
             "at the stripped paths",
             r.returncode == 0
             and (sh_path(slash_dir) + "/db/data.sqlite-wal") in r.stdout
             and (sh_path(slash_dir) + "/uploads") in r.stderr
             and "//" not in r.stdout + r.stderr
             and os.path.exists(slash_out_b)
             and os.path.exists(slash_out_b + "-wal"),
             "exit %d, stdout %r, stderr %r" % (
                 r.returncode, r.stdout[-300:], r.stderr[-300:]))
        write(db, saved_rows, 0o644)
        # 8m. A manual save under a stamp-shaped name inside $BACKUP_DIR is
        # the rotation's own name: do_prune walks $BACKUP_DIR/$SCHEDULED_STAMP,
        # so the copy the save wrote occupied a backup_keep slot and was
        # deleted on the next scheduled run — the docs' "never pruned" promise
        # was false for exactly the target an operator reaches for when
        # copying the scheduled name by hand. The save now refuses the
        # collision by name instead of writing a copy the rotation eats.
        stamp_target = os.path.join(backup_dir, "data-20260101-0300.sqlite")
        r = run([sh, bk_path, "save", stamp_target], helper_env, cwd=tmp)
        case("a manual save under a stamp-shaped name is refused, not written",
             r.returncode != 0
             and "data-20260101-0300.sqlite" in r.stderr
             and "rotation" in r.stderr
             and not os.path.exists(stamp_target),
             "exit %d, stderr %r, exists %r"
             % (r.returncode, r.stderr[-300:], os.path.exists(stamp_target)))
        # The refusal is for the collision, not for stamp-shaped names in
        # general: the default manual target beside the rotation still saves.
        r = run([sh, bk_path, "save", out], helper_env, cwd=tmp)
        case("the default manual save still works after the refusal",
             r.returncode == 0 and os.path.exists(out),
             "exit %d, stderr %r" % (r.returncode, r.stderr[-200:]))
        # 9. the dashboard password reaches procd as INITIAL_PASSWORD, and an
        # empty one exports nothing. The gateway has no built-in password: with
        # none set, a fresh install refuses a remote login until the password is
        # changed on the router itself, which is the right default but leaves an
        # operator who reaches the dashboard over the LAN stuck without a shell.
        # Self-contained recorder: this block defines its own procd_set_param so
        # it shares no line with the other harness cases.
        def start_pw(pw):
            captured = os.path.join(tmp, "procd_pw.log")
            open(captured, "w").close()
            injected = (
                "CFG_enabled=1\n"
                "CFG_port=20130\n"
                "CFG_host=''\n"
                "CFG_data_dir=" + sh_path(data_dir) + "\n"
                "CFG_auto_update=0\n"
                "CFG_jwt_secret=''\n"
                "CFG_log_level=info\n"
                "CFG_healthcheck=0\n"
                "CFG_open_lan=0\n"
                "CFG_initial_password=" + shquote(pw) + "\n"
            )
            recorder = ("procd_set_param() { printf '%s\\n' \"$*\" >> \""
                        + sh_path(captured) + "\"; }\n")
            path = os.path.join(tmp, "start_pw.sh")
            write(path, prelude + recorder + injected + retarget(body) + "\nstart_service\n")
            r = run([sh, path], env, cwd=tmp)
            r.procd = open(captured).read()
            return r

        def contains_pw(procd, pw):
            """True when `procd_set_param env INITIAL_PASSWORD=<pw>` appears."""
            return ("env INITIAL_PASSWORD=" + pw) in procd

        # An operator-chosen password may contain anything: a space, a single
        # quote, a `$` that the shell would otherwise expand. The injected
        # option goes through `shquote` so each value reaches the init script
        # byte-exact, and the case pins that.
        for pw in ("s3cret-pass", "has space", "has'single", "has$dollar", "has\"quote"):
            r = start_pw(pw)
            case("initial_password %r becomes INITIAL_PASSWORD" % pw,
                 contains_pw(r.procd, pw),
                 "procd params: %r" % (r.procd,))
        r = start_pw("")
        case("empty initial_password exports nothing",
             "INITIAL_PASSWORD" not in r.procd,
             "procd params: %r" % (r.procd,))
        case("empty initial_password does not abort start", r.returncode == 0,
             "exit %d, stderr %r" % (r.returncode, r.stderr[-200:]))
        # 9a. the session cookie's Secure attribute reaches procd as
        # AUTH_COOKIE_SECURE, and only when the option asks for it. The
        # gateway sets httpOnly and SameSite=Lax on every start and marks
        # the cookie Secure only when it is asked to, so before this option
        # existed an operator terminating TLS in front of the package's
        # proxy pair had no way to ask. The export is opt-in because a
        # browser that receives a Secure cookie over plain HTTP never
        # sends it back: a dashboard reached over plain HTTP would see
        # every login fail. Self-contained recorder, the same shape as the
        # password block above.
        def start_cookie(flag):
            captured = os.path.join(tmp, "procd_cookie.log")
            open(captured, "w").close()
            injected = (
                "CFG_enabled=1\n"
                "CFG_port=20130\n"
                "CFG_host=''\n"
                "CFG_data_dir=" + sh_path(data_dir) + "\n"
                "CFG_auto_update=0\n"
                "CFG_jwt_secret=''\n"
                "CFG_log_level=info\n"
                "CFG_healthcheck=0\n"
                "CFG_open_lan=0\n"
                "CFG_auth_cookie_secure=" + shquote(flag) + "\n"
            )
            recorder = ("procd_set_param() { printf '%s\\n' \"$*\" >> \""
                        + sh_path(captured) + "\"; }\n")
            path = os.path.join(tmp, "start_cookie.sh")
            write(path, prelude + recorder + injected + retarget(body)
                  + "\nstart_service\n")
            r = run([sh, path], env, cwd=tmp)
            r.procd = open(captured).read()
            return r

        r = start_cookie("1")
        case("auth_cookie_secure 1 becomes AUTH_COOKIE_SECURE",
             "env AUTH_COOKIE_SECURE=true" in r.procd,
             "procd params: %r" % (r.procd,))
        case("auth_cookie_secure 1 does not abort start",
             r.returncode == 0 and r.stderr.strip() == "",
             "exit %d, stderr %r" % (r.returncode, r.stderr[-200:]))
        # The default and every other spelling export nothing, the way the
        # other export-gating options behave. The read is an arithmetic
        # compare, so this is the same guard every boolean option in the
        # file carries: a present-but-empty option is a value, not an
        # absent one, and an empty operand is an error in ash ("bad
        # number") that takes the branch on the error status instead of
        # on a value.
        for flag in ("0", "", "true", "yes", "on", "1 "):
            r = start_cookie(flag)
            case("auth_cookie_secure %r exports nothing" % flag,
                 "AUTH_COOKIE_SECURE" not in r.procd,
                 "procd params: %r" % (r.procd,))
            case("auth_cookie_secure %r leaves stderr clean" % flag,
                 r.returncode == 0 and r.stderr.strip() == "",
                 "exit %d, stderr %r" % (r.returncode, r.stderr[-200:]))
        # 9b. the three web stealth executors' plain-HTTP switches reach procd
        # as GEMINI_WEB_PLAIN_HTTP / DEEPSEEK_WEB_PLAIN_HTTP /
        # GROK_WEB_PLAIN_HTTP, and only when the operator asks for them. The
        # gateway reads each one with `os.Getenv(...) == "1"`
        # (gemini_web_stealth.go, deepseek_web_transport.go,
        # grok_web_transport.go), so the export is the literal 1 and the
        # default is off: no export leaves the stealth transport the gateway
        # was built with in place. Self-contained recorder, the same shape as
        # the cookie block above.
        plain_http_vars = (
            ("gemini_web_plain_http", "GEMINI_WEB_PLAIN_HTTP"),
            ("deepseek_web_plain_http", "DEEPSEEK_WEB_PLAIN_HTTP"),
            ("grok_web_plain_http", "GROK_WEB_PLAIN_HTTP"),
        )

        def start_plain(option, value):
            captured = os.path.join(tmp, "procd_plain.log")
            open(captured, "w").close()
            injected = (
                "CFG_enabled=1\n"
                "CFG_port=20130\n"
                "CFG_host=''\n"
                "CFG_data_dir=" + sh_path(data_dir) + "\n"
                "CFG_auto_update=0\n"
                "CFG_jwt_secret=''\n"
                "CFG_log_level=info\n"
                "CFG_healthcheck=0\n"
                "CFG_open_lan=0\n"
                "CFG_" + option + "=" + shquote(value) + "\n"
            )
            recorder = ("procd_set_param() { printf '%s\\n' \"$*\" >> \""
                        + sh_path(captured) + "\"; }\n")
            path = os.path.join(tmp, "start_plain.sh")
            write(path, prelude + recorder + injected + retarget(body)
                  + "\nstart_service\n")
            r = run([sh, path], env, cwd=tmp)
            r.procd = open(captured).read()
            return r

        for option, env_name in plain_http_vars:
            r = start_plain(option, "1")
            case("%s 1 becomes %s=1" % (option, env_name),
                 ("env %s=1" % env_name) in r.procd,
                 "procd params: %r" % (r.procd,))
            case("%s 1 does not abort start" % option,
                 r.returncode == 0 and r.stderr.strip() == "",
                 "exit %d, stderr %r" % (r.returncode, r.stderr[-200:]))
            # The default and every other spelling export nothing: the gateway
            # compares against the exact "1", so anything else leaves the
            # stealth transport alone. The read is an arithmetic compare, so
            # this is the same guard every boolean option in the file carries:
            # a present-but-empty option is a value, not an absent one, and an
            # empty operand is an error in ash ("bad number") that takes the
            # branch on the error status instead of on a value.
            for flag in ("0", "", "true", "yes", "on", "1 "):
                r = start_plain(option, flag)
                case("%s %r exports nothing" % (option, flag),
                     env_name not in r.procd,
                     "procd params: %r" % (r.procd,))
                case("%s %r leaves stderr clean" % (option, flag),
                     r.returncode == 0 and r.stderr.strip() == "",
                     "exit %d, stderr %r" % (r.returncode, r.stderr[-200:]))
        # 9c. the Antigravity OAuth app override pair reaches procd as
        # ANTIGRAVITY_OAUTH_CLIENT_ID / ANTIGRAVITY_OAUTH_CLIENT_SECRET,
        # and only when the operator set them. The gateway reads each with
        # os.Getenv (handlers/oauth/antigravity.go) and keeps the packaged
        # app while the value is empty or absent, so "unset" is the state
        # every box ships in: an empty option exports nothing rather than
        # an empty variable. Both are plain strings handed to the token
        # exchange verbatim, so the one bound is length — no app credential
        # is anywhere near 256 bytes, and a pasted blob that long is
        # refused whole and logged. Self-contained recorder, the same
        # shape as the plain-HTTP block above.
        antigravity_vars = (
            ("antigravity_oauth_client_id", "ANTIGRAVITY_OAUTH_CLIENT_ID"),
            ("antigravity_oauth_client_secret", "ANTIGRAVITY_OAUTH_CLIENT_SECRET"),
        )

        def start_antigravity(option, value):
            captured = os.path.join(tmp, "procd_antigravity.log")
            open(captured, "w").close()
            injected = (
                "CFG_enabled=1\n"
                "CFG_port=20130\n"
                "CFG_host=''\n"
                "CFG_data_dir=" + sh_path(data_dir) + "\n"
                "CFG_auto_update=0\n"
                "CFG_jwt_secret=''\n"
                "CFG_log_level=info\n"
                "CFG_healthcheck=0\n"
                "CFG_open_lan=0\n"
                "CFG_" + option + "=" + shquote(value) + "\n"
            )
            recorder = ("procd_set_param() { printf '%s\\n' \"$*\" >> \""
                        + sh_path(captured) + "\"; }\n")
            path = os.path.join(tmp, "start_antigravity.sh")
            write(path, prelude + recorder + injected + retarget(body)
                  + "\nstart_service\n")
            r = run([sh, path], env, cwd=tmp)
            r.procd = open(captured).read()
            return r

        for option, env_name in antigravity_vars:
            # A value an operator would actually paste: a Google-issued
            # client id and a client secret.
            value = ("1234567890-abcdef.apps.googleusercontent.com"
                     if env_name.endswith("_ID") else "GOCSPX-secret-value")
            r = start_antigravity(option, value)
            case("%s becomes %s" % (option, env_name),
                 ("env %s=%s" % (env_name, value)) in r.procd,
                 "procd params: %r" % (r.procd,))
            case("%s does not abort start" % option,
                 r.returncode == 0 and r.stderr.strip() == "",
                 "exit %d, stderr %r" % (r.returncode, r.stderr[-200:]))
            # The default: empty exports nothing. The gateway takes the
            # packaged app while the variable is absent, and an empty
            # variable would be read the same way — the export keeps the
            # two states distinct so a deliberately blanked option keeps
            # the gateway's own app exactly as an absent option does.
            r = start_antigravity(option, "")
            case("empty %s exports nothing" % option,
                 env_name not in r.procd,
                 "procd params: %r" % (r.procd,))
            case("empty %s does not abort start" % option,
                 r.returncode == 0 and r.stderr.strip() == "",
                 "exit %d, stderr %r" % (r.returncode, r.stderr[-200:]))
            # The bound: 256 bytes is longer than any app credential, so a
            # longer value is a pasted blob. It is refused whole and logged
            # naming the option, the way base_url and trusted_proxies above
            # name theirs, instead of reaching the environment as a
            # variable the token exchange cannot use.
            open(logger_file, "w").close()
            r = start_antigravity(option, "x" * 257)
            case("a %s longer than 256 bytes exports nothing" % option,
                 env_name not in r.procd,
                 "procd params: %r" % (r.procd,))
            case("a long %s is logged and does not abort start" % option,
                 r.returncode == 0 and r.stderr.strip() == ""
                 and "is longer than 256 bytes" in open(logger_file).read(),
                 "exit %d, stderr %r, logger %r"
                 % (r.returncode, r.stderr[-200:],
                    open(logger_file).read()[-200:]))
        # 9d. the two GitHub mirrors for the jailbreak importer reach procd as
        # GITHUB_API_MIRROR / GITHUB_RAW_MIRROR. The gateway reads both as the
        # base URL in front of api.github.com and raw.githubusercontent.com
        # (jailbreak_import.go), defaulting to GitHub, so empty leaves those
        # hosts in place and the export is opt-in. A mirror base is a URL, not
        # necessarily an origin — a gh-proxy base carries the upstream path
        # after the host — so the guard is the scheme plus a length bound.
        # Self-contained recorder, the same shape as the plain-HTTP block
        # above.
        mirror_vars = (
            ("github_api_mirror", "GITHUB_API_MIRROR"),
            ("github_raw_mirror", "GITHUB_RAW_MIRROR"),
        )

        def start_mirror(option, value):
            captured = os.path.join(tmp, "procd_mirror.log")
            open(captured, "w").close()
            injected = (
                "CFG_enabled=1\n"
                "CFG_port=20130\n"
                "CFG_host=''\n"
                "CFG_data_dir=" + sh_path(data_dir) + "\n"
                "CFG_auto_update=0\n"
                "CFG_jwt_secret=''\n"
                "CFG_log_level=info\n"
                "CFG_healthcheck=0\n"
                "CFG_open_lan=0\n"
                "CFG_" + option + "=" + shquote(value) + "\n"
            )
            recorder = ("procd_set_param() { printf '%s\\n' \"$*\" >> \""
                        + sh_path(captured) + "\"; }\n")
            path = os.path.join(tmp, "start_mirror.sh")
            write(path, prelude + recorder + injected + retarget(body)
                  + "\nstart_service\n")
            r = run([sh, path], env, cwd=tmp)
            r.procd = open(captured).read()
            return r

        for option, env_name in mirror_vars:
            for good in ("https://mirror.example.com",
                         "http://mirror.lan:8080",
                         "https://ghproxy.net/https://github.com"):
                r = start_mirror(option, good)
                case("%s %s becomes %s" % (option, good, env_name),
                     ("env %s=%s" % (env_name, good)) in r.procd,
                     "procd params: %r" % (r.procd,))
                case("%s %s does not abort start" % (option, good),
                     r.returncode == 0 and r.stderr.strip() == "",
                     "exit %d, stderr %r" % (r.returncode, r.stderr[-200:]))
            # Empty is the default and keeps GitHub itself in front of the
            # importer, and a value without an http(s) scheme or past the
            # length bound exports nothing rather than a base the gateway's
            # next hop cannot use.
            r = start_mirror(option, "")
            case("an empty %s exports nothing" % option,
                 env_name not in r.procd and r.returncode == 0,
                 "procd params: %r" % (r.procd,))
            for bad in ("mirror.example.com", "ftp://mirror.example.com",
                        "HTTPS://mirror.example.com",
                        "https://" + "a" * 600):
                r = start_mirror(option, bad)
                case("%s %r exports nothing"
                     % (option, bad[:40] + ("..." if len(bad) > 40 else "")),
                     env_name not in r.procd,
                     "procd params: %r" % (r.procd,))
                case("%s %r leaves stderr clean"
                     % (option, bad[:40] + ("..." if len(bad) > 40 else "")),
                     r.returncode == 0 and r.stderr.strip() == "",
                     "exit %d, stderr %r" % (r.returncode, r.stderr[-200:]))

        # 9e. the reserved client key reaches procd as 9ROUTER_API_KEY, and
        # only when it holds a key the gateway's importer could have stored.
        # The gateway reserves 9ROUTER_API_KEY for the operator's own key
        # (apikeys_import.go:39): the import refuses to overwrite the row
        # holding the same secret, so the variable is what keeps that
        # credential from being duplicated into a second row nobody can see.
        # A value the importer could never have stored — whitespace, a byte
        # outside the key alphabet, a length outside 32..256 — can never
        # equal a stored key, so it is refused with a log line instead of
        # exported as a variable that matches nothing. Empty (the default)
        # exports nothing and the import path is unrestricted. Self-contained
        # recorder, the same shape as the blocks above.

        def start_reserved(value):
            captured = os.path.join(tmp, "procd_reserved.log")
            open(captured, "w").close()
            injected = (
                "CFG_enabled=1\n"
                "CFG_port=20130\n"
                "CFG_host=''\n"
                "CFG_data_dir=" + sh_path(data_dir) + "\n"
                "CFG_auto_update=0\n"
                "CFG_jwt_secret=''\n"
                "CFG_log_level=info\n"
                "CFG_healthcheck=0\n"
                "CFG_open_lan=0\n"
                "CFG_reserved_api_key=" + shquote(value) + "\n"
            )
            recorder = ("procd_set_param() { printf '%s\\n' \"$*\" >> \""
                        + sh_path(captured) + "\"; }\n")
            path = os.path.join(tmp, "start_reserved.sh")
            write(path, prelude + recorder + injected + retarget(body)
                  + "\nstart_service\n")
            r = run([sh, path], env, cwd=tmp)
            r.procd = open(captured).read()
            return r

        r = start_reserved("sk-" + "a" * 29)
        case("a well-formed reserved_api_key becomes 9ROUTER_API_KEY",
             "env 9ROUTER_API_KEY=" in r.procd,
             "procd params: %r" % (r.procd,))
        case("a well-formed reserved_api_key does not abort start",
             r.returncode == 0 and r.stderr.strip() == "",
             "exit %d, stderr %r" % (r.returncode, r.stderr[-200:]))
        r = start_reserved("")
        case("empty reserved_api_key exports nothing",
             "9ROUTER_API_KEY" not in r.procd,
             "procd params: %r" % (r.procd,))
        case("empty reserved_api_key does not abort start",
             r.returncode == 0 and r.stderr.strip() == "",
             "exit %d, stderr %r" % (r.returncode, r.stderr[-200:]))
        for bad in ("sk-" + "a" * 27,        # 30 chars: one under the floor
                    "sk-" + "a" * 254,       # 257 chars: one over the ceiling
                    "sk-" + "a" * 28 + "!",  # a byte outside the key alphabet
                    "sk-" + "a" * 28 + " "):  # trailing whitespace
            r = start_reserved(bad)
            case("reserved_api_key %r exports nothing" % bad,
                 "9ROUTER_API_KEY" not in r.procd,
                 "procd params: %r" % (r.procd,))
            case("reserved_api_key %r does not abort start" % bad,
                 r.returncode == 0 and r.stderr.strip() == "",
                 "exit %d, stderr %r" % (r.returncode, r.stderr[-200:]))

        # 9c. The three Azure OpenAI options reach procd as AZURE_ENDPOINT /
        # AZURE_API_VERSION / AZURE_DEPLOYMENT, and only when set: the
        # gateway reads each from the environment (provider_azure.go:
        # AZURE_ENDPOINT with api.openai.com as its own fallback,
        # AZURE_API_VERSION with 2024-10-01-preview, AZURE_DEPLOYMENT with
        # the model's name), so empty — the packaged default — exports
        # nothing and keeps the gateway's own values. A value the guard
        # refuses is exported nowhere, so the page can never show a stored
        # Azure setting the service drops. Self-contained recorder, the
        # same shape as the plain-HTTP block above.
        azure_strings = (
            ("azure_endpoint", "AZURE_ENDPOINT"),
            ("azure_api_version", "AZURE_API_VERSION"),
            ("azure_deployment", "AZURE_DEPLOYMENT"),
        )

        def start_azure(option, value):
            captured = os.path.join(tmp, "procd_azure.log")
            open(captured, "w").close()
            injected = (
                "CFG_enabled=1\n"
                "CFG_port=20130\n"
                "CFG_host=''\n"
                "CFG_data_dir=" + sh_path(data_dir) + "\n"
                "CFG_auto_update=0\n"
                "CFG_jwt_secret=''\n"
                "CFG_log_level=info\n"
                "CFG_healthcheck=0\n"
                "CFG_open_lan=0\n"
                "CFG_" + option + "=" + shquote(value) + "\n"
            )
            recorder = ("procd_set_param() { printf '%s\\n' \"$*\" >> \""
                        + sh_path(captured) + "\"; }\n")
            path = os.path.join(tmp, "start_azure.sh")
            write(path, prelude + recorder + injected + retarget(body)
                  + "\nstart_service\n")
            r = run([sh, path], env, cwd=tmp)
            r.procd = open(captured).read()
            return r

        for option, env_name in azure_strings:
            # Empty is the packaged default and exports nothing: an empty
            # variable in the environment is not the same contract as an
            # unset one, because the gateway reads "" and keeps its own
            # default either way but a set-but-empty value is what a page
            # that cleared its field leaves behind.
            r = start_azure(option, "")
            case("%s '' exports nothing" % option,
                 env_name not in r.procd,
                 "procd params: %r" % (r.procd,))
            case("%s '' does not abort start" % option,
                 r.returncode == 0 and r.stderr.strip() == "",
                 "exit %d, stderr %r" % (r.returncode, r.stderr[-200:]))
        r = start_azure("azure_endpoint",
                        "https://my-resource.openai.azure.com")
        case("azure_endpoint becomes AZURE_ENDPOINT",
             "env AZURE_ENDPOINT=https://my-resource.openai.azure.com"
             in r.procd,
             "procd params: %r" % (r.procd,))
        case("azure_endpoint does not abort start",
             r.returncode == 0 and r.stderr.strip() == "",
             "exit %d, stderr %r" % (r.returncode, r.stderr[-200:]))
        # A path is part of an Azure endpoint (an API-management gateway
        # prefixes one), so the byte set carries the separator a URL needs
        # and refuses what is neither: a scheme-less value, whitespace, a
        # query string's '?' and '#'.
        for good in ('http://127.0.0.1:20130',
                     'https://res.openai.azure.com/openai',
                     'https://9router.lan'):
            r = start_azure("azure_endpoint", good)
            case("azure_endpoint (%s) is exported" % good,
                 ("env AZURE_ENDPOINT=%s" % good) in r.procd,
                 "procd params: %r" % (r.procd,))
        for bad in ('my-resource.openai.azure.com', 'ftp://x.invalid',
                    'https://res.openai.azure.com?api-version=2024',
                    'https://res openai azure com', 'https://'):
            r = start_azure("azure_endpoint", bad)
            case("azure_endpoint (%r) exports nothing" % (bad,),
                 "AZURE_ENDPOINT" not in r.procd
                 and r.returncode == 0 and r.stderr.strip() == "",
                 "procd params: %r, exit %d, stderr %r"
                 % (r.procd, r.returncode, r.stderr[-200:]))
        # The two bounded strings: exported verbatim when they fit, and
        # exported nothing when they do not. 64 characters is Azure's own
        # limit for a deployment name, so a longer value is a copy-paste
        # error the gateway would build into a URL it cannot call.
        for option, env_name in (
                ("azure_api_version", "AZURE_API_VERSION"),
                ("azure_deployment", "AZURE_DEPLOYMENT")):
            for value in ('2024-10-01-preview', 'gpt-4', 'a' * 64):
                ok = 1 if len(value) <= 64 else 0
                r = start_azure(option, value)
                case("%s (%d chars) is %s" % (option, len(value),
                                              "exported" if ok else
                                              "refused"),
                     ("env %s=%s" % (env_name, value) in r.procd) == bool(ok)
                     and r.returncode == 0 and r.stderr.strip() == "",
                     "procd params: %r, exit %d, stderr %r"
                     % (r.procd, r.returncode, r.stderr[-200:]))
            r = start_azure(option, 'a' * 65)
            case("%s (65 chars) exports nothing" % option,
                 env_name not in r.procd
                 and r.returncode == 0 and r.stderr.strip() == "",
                 "procd params: %r, exit %d, stderr %r"
                 % (r.procd, r.returncode, r.stderr[-200:]))
        # 9l. the seven Zcode client-identity overrides reach procd as the
        # ZCODE_IDENTITY_* variables and ZCODE_SESSION_SEED, and only when the
        # operator set them. The gateway reads each with zcodeEnvOr — os.Getenv
        # plus a TrimSpace and a fallback (zcode.go) — so an absent variable is
        # the packaged default (unknown, the runtime's own GOOS-GOARCH,
        # production, en, UTC, unknown and 9router-zcode), and an empty option
        # is not the same contract: "unset" is the state every box ships in,
        # which is what exporting only when set preserves. The six identity
        # values land in the start-plan request headers (zcodeLLMHeaders:
        # x-zcode-app-version, x-platform, x-release-channel, x-client-language,
        # x-client-timezone, x-os-version) and the seed keys the HMAC every
        # session id is derived from (zcodeSessionID), so the guard is one line
        # of header-safe bytes at a bounded length. Self-contained recorder, the
        # same shape as the blocks above.
        zcode_identity_vars = (
            ("zcode_identity_app_version", "ZCODE_IDENTITY_APP_VERSION",
             "1.2.3", 128),
            ("zcode_identity_platform", "ZCODE_IDENTITY_PLATFORM",
             "linux-mipsel", 128),
            ("zcode_identity_release_channel", "ZCODE_IDENTITY_RELEASE_CHANNEL",
             "stable", 128),
            ("zcode_identity_language", "ZCODE_IDENTITY_LANGUAGE",
             "zh-CN", 128),
            ("zcode_identity_timezone", "ZCODE_IDENTITY_TIMEZONE",
             "Asia/Shanghai", 128),
            ("zcode_identity_os_version", "ZCODE_IDENTITY_OS_VERSION",
             "OpenWrt_23.05", 128),
            ("zcode_identity_session_seed", "ZCODE_SESSION_SEED",
             "9router-zcode-" + "a" * 48, 256),
        )

        def start_zcode(option, value):
            captured = os.path.join(tmp, "procd_zcode.log")
            open(captured, "w").close()
            injected = (
                "CFG_enabled=1\n"
                "CFG_port=20130\n"
                "CFG_host=''\n"
                "CFG_data_dir=" + sh_path(data_dir) + "\n"
                "CFG_auto_update=0\n"
                "CFG_jwt_secret=''\n"
                "CFG_log_level=info\n"
                "CFG_healthcheck=0\n"
                "CFG_open_lan=0\n"
                "CFG_" + option + "=" + shquote(value) + "\n"
            )
            recorder = ("procd_set_param() { printf '%s\\n' \"$*\" >> \""
                        + sh_path(captured) + "\"; }\n")
            path = os.path.join(tmp, "start_zcode.sh")
            write(path, prelude + recorder + injected + retarget(body)
                  + "\nstart_service\n")
            r = run([sh, path], env, cwd=tmp)
            r.procd = open(captured).read()
            return r

        # 9m. the four output-mode flags reach procd as RTK_ENABLED /
        # CAVEMAN_ENABLED / PONYTAIL_ENABLED / ADHD_ENABLED. The gateway
        # reads them in params.go: RTK_ENABLED is a tripwire — anything but
        # the exact "false" is enabled, so it ships on — while CAVEMAN,
        # PONYTAIL and ADHD are enabled only by the exact "true" and ship
        # off. So output_rtk's '0' must export the exact "false" (an unset
        # variable is the on state the tripwire defaults to), and the other
        # three's '0' leaves the variable unset: unset is the state every box
        # ships in for those. Self-contained recorder, the same shape as the
        # blocks above.
        output_modes = (
            ("output_rtk", "RTK_ENABLED"),
            ("output_caveman", "CAVEMAN_ENABLED"),
            ("output_ponytail", "PONYTAIL_ENABLED"),
            ("output_adhd", "ADHD_ENABLED"),
        )

        def start_mode(option, value):
            captured = os.path.join(tmp, "procd_mode.log")
            open(captured, "w").close()
            injected = (
                "CFG_enabled=1\n"
                "CFG_port=20130\n"
                "CFG_host=''\n"
                "CFG_data_dir=" + sh_path(data_dir) + "\n"
                "CFG_auto_update=0\n"
                "CFG_jwt_secret=''\n"
                "CFG_log_level=info\n"
                "CFG_healthcheck=0\n"
                "CFG_open_lan=0\n"
                "CFG_" + option + "=" + shquote(value) + "\n"
            )
            recorder = ("procd_set_param() { printf '%s\\n' \"$*\" >> \""
                        + sh_path(captured) + "\"; }\n")
            path = os.path.join(tmp, "start_mode.sh")
            write(path, prelude + recorder + injected + retarget(body)
                  + "\nstart_service\n")
            r = run([sh, path], env, cwd=tmp)
            r.procd = open(captured).read()
            return r

        for option, env_name, value, limit in zcode_identity_vars:
            # A value an operator would actually set: a version, a
            # GOOS-GOARCH platform, a release channel, a language tag, an
            # IANA zone, the os string the box reports and a seed. Each one
            # reaches procd verbatim, so what the page stores is what the
            # gateway's zcodeEnvOr reads.
            r = start_zcode(option, value)
            case("%s becomes %s" % (option, env_name),
                 ("env %s=%s" % (env_name, value)) in r.procd,
                 "procd params: %r" % (r.procd,))
            case("%s does not abort start" % option,
                 r.returncode == 0 and r.stderr.strip() == "",
                 "exit %d, stderr %r" % (r.returncode, r.stderr[-200:]))
            # The default: empty exports nothing. An empty variable in the
            # environment is read the same way as an absent one, but it is
            # not the same contract — a page that cleared its field leaves
            # a set-but-empty option behind.
            r = start_zcode(option, "")
            case("empty %s exports nothing" % option,
                 env_name not in r.procd,
                 "procd params: %r" % (r.procd,))
            case("empty %s does not abort start" % option,
                 r.returncode == 0 and r.stderr.strip() == "",
                 "exit %d, stderr %r" % (r.returncode, r.stderr[-200:]))
            # The bound: a value past it is a pasted blob, refused whole and
            # logged naming the option rather than exported as a header
            # nobody asked for.
            open(logger_file, "w").close()
            r = start_zcode(option, "x" * (limit + 1))
            case("%s past %d bytes exports nothing" % (option, limit),
                 env_name not in r.procd
                 and r.returncode == 0 and r.stderr.strip() == "",
                 "procd params: %r, exit %d, stderr %r"
                 % (r.procd, r.returncode, r.stderr[-200:]))
            case("%s past %d bytes is logged and does not abort start"
                 % (option, limit),
                 r.returncode == 0 and r.stderr.strip() == ""
                 and "exporting nothing" in open(logger_file).read(),
                 "exit %d, stderr %r, logger %r"
                 % (r.returncode, r.stderr[-200:],
                    open(logger_file).read()[-200:]))
            # A value at the bound is still a real value and is exported.
            r = start_zcode(option, "x" * limit)
            case("%s at %d bytes is exported" % (option, limit),
                 ("env %s=%s" % (env_name, "x" * limit)) in r.procd,
                 "procd params: %r" % (r.procd,))
            # A control byte is the one that turns a header value into two:
            # the identity values are written into the start-plan request
            # headers, so a value carrying one is refused whole. The case
            # carries a CR rather than a newline because the shared
            # config_load stub evals `set` one line at a time, so a value
            # with a newline in it breaks the stub's own quoting before the
            # init ever reads it.
            r = start_zcode(option, "1.2.3\rX-Injected: yes")
            case("%s carrying a control byte exports nothing" % option,
                 env_name not in r.procd
                 and r.returncode == 0 and r.stderr.strip() == "",
                 "procd params: %r, exit %d, stderr %r"
                 % (r.procd, r.returncode, r.stderr[-200:]))
            # A byte outside the header-safe set (a quote, a semicolon, a
            # '#') is refused the same way.
            r = start_zcode(option, "1.2.3; reboot")
            case("%s carrying a byte outside the set exports nothing"
                 % option,
                 env_name not in r.procd
                 and r.returncode == 0 and r.stderr.strip() == "",
                 "procd params: %r, exit %d, stderr %r"
                 % (r.procd, r.returncode, r.stderr[-200:]))
        # The blanks around a pasted value are the gateway's to trim
        # (zcodeEnvOr's TrimSpace), so the export trims them itself and a
        # value that is nothing but blanks exports nothing at all.
        r = start_zcode("zcode_identity_timezone", " Asia/Shanghai ")
        case("a timezone padded with blanks is exported trimmed",
             "env ZCODE_IDENTITY_TIMEZONE=Asia/Shanghai" in r.procd,
             "procd params: %r" % (r.procd,))
        r = start_zcode("zcode_identity_timezone", "   ")
        case("a timezone of only blanks exports nothing",
             "ZCODE_IDENTITY_TIMEZONE" not in r.procd
             and r.returncode == 0 and r.stderr.strip() == "",
             "procd params: %r, exit %d, stderr %r"
             % (r.procd, r.returncode, r.stderr[-200:]))
        # The seed's bound is the longer of the two: it keys the HMAC every
        # session id is derived from, so a longer seed is a legitimate
        # choice, and one past 256 bytes is a pasted blob.
        r = start_zcode("zcode_identity_session_seed", "s" * 200)
        case("a session seed of 200 bytes is exported",
             "env ZCODE_SESSION_SEED=" + "s" * 200 in r.procd,
             "procd params: %r" % (r.procd,))
        r = start_zcode("zcode_identity_session_seed", "s" * 257)
        case("a session seed past 256 bytes exports nothing",
             "ZCODE_SESSION_SEED" not in r.procd
             and r.returncode == 0 and r.stderr.strip() == "",
             "procd params: %r, exit %d, stderr %r"
             % (r.procd, r.returncode, r.stderr[-200:]))

        for option, env_name in output_modes:
            tripwire = env_name == "RTK_ENABLED"
            # '1' is the enabling state for all four: RTK_ENABLED=true is
            # what the tripwire reads as on, and the exact "true" is what
            # enables the other three.
            r = start_mode(option, "1")
            case("%s 1 becomes %s=true" % (option, env_name),
                 ("env %s=true" % env_name) in r.procd,
                 "procd params: %r" % (r.procd,))
            case("%s 1 does not abort start" % option,
                 r.returncode == 0 and r.stderr.strip() == "",
                 "exit %d, stderr %r" % (r.returncode, r.stderr[-200:]))
            # '0' is the disabling state, and the two env shapes are not the
            # same: the tripwire treats an unset variable as on, so the
            # export must be the exact "false"; the other three compare
            # against "true", so unset is off and exporting nothing is the
            # state a box with the flag off ships in.
            r = start_mode(option, "0")
            if tripwire:
                case("%s 0 becomes %s=false" % (option, env_name),
                     ("env %s=false" % env_name) in r.procd,
                     "procd params: %r" % (r.procd,))
            else:
                case("%s 0 exports nothing" % option,
                     env_name not in r.procd,
                     "procd params: %r" % (r.procd,))
            case("%s 0 does not abort start" % option,
                 r.returncode == 0 and r.stderr.strip() == "",
                 "exit %d, stderr %r" % (r.returncode, r.stderr[-200:]))
            # The arithmetic guard: a present-but-empty option is a value,
            # not an absent one, and an empty operand is an error in ash
            # that takes the branch on the error status instead of on a
            # value. Each option's own default stands — 1 for the tripwire
            # (RTK ships on), 0 for the other three.
            for flag in ("", "true", "yes", "on", "1 "):
                r = start_mode(option, flag)
                if tripwire:
                    case("%s %r reads as its default 1" % (option, flag),
                         "env RTK_ENABLED=true" in r.procd
                         and r.returncode == 0,
                         "procd params: %r" % (r.procd,))
                else:
                    case("%s %r exports nothing" % (option, flag),
                         env_name not in r.procd
                         and r.returncode == 0,
                         "procd params: %r" % (r.procd,))
                case("%s %r leaves stderr clean" % (option, flag),
                     r.returncode == 0 and r.stderr.strip() == "",
                     "exit %d, stderr %r" % (r.returncode, r.stderr[-200:]))
        # 9f. the jailbreak importer's private-network switch reaches procd as
        # JAILBREAK_IMPORT_ALLOW_PRIVATE, and only when the operator asks for
        # it. The gateway compares the variable against the exact "1"
        # (jailbreak_import.go:84), so the export is the literal 1 and the
        # default is off: no export leaves every import from a private
        # address refused, which is what stops a jailbreak repository URL
        # from resolving against the router's own LAN — an SSRF surface the
        # dashboard hands to any authenticated admin. Self-contained
        # recorder, the same shape as the plain-HTTP block above.

        def start_jailbreak(value):
            captured = os.path.join(tmp, "procd_jailbreak.log")
            open(captured, "w").close()
            injected = (
                "CFG_enabled=1\n"
                "CFG_port=20130\n"
                "CFG_host=''\n"
                "CFG_data_dir=" + sh_path(data_dir) + "\n"
                "CFG_auto_update=0\n"
                "CFG_jwt_secret=''\n"
                "CFG_log_level=info\n"
                "CFG_healthcheck=0\n"
                "CFG_open_lan=0\n"
                "CFG_jailbreak_import_allow_private=" + shquote(value) + "\n"
            )
            recorder = ("procd_set_param() { printf '%s\\n' \"$*\" >> \""
                        + sh_path(captured) + "\"; }\n")
            path = os.path.join(tmp, "start_jailbreak.sh")
            write(path, prelude + recorder + injected + retarget(body)
                  + "\nstart_service\n")
            r = run([sh, path], env, cwd=tmp)
            r.procd = open(captured).read()
            return r

        r = start_jailbreak("1")
        case("jailbreak_import_allow_private 1 becomes "
             "JAILBREAK_IMPORT_ALLOW_PRIVATE=1",
             "env JAILBREAK_IMPORT_ALLOW_PRIVATE=1" in r.procd,
             "procd params: %r" % (r.procd,))
        case("jailbreak_import_allow_private 1 does not abort start",
             r.returncode == 0 and r.stderr.strip() == "",
             "exit %d, stderr %r" % (r.returncode, r.stderr[-200:]))
        # The default and every other spelling export nothing: the gateway
        # compares against the exact "1", so anything else leaves the
        # private-network refusal in place. The read is an arithmetic
        # compare, so this is the same guard every boolean option in the
        # file carries: a present-but-empty option is a value, not an
        # absent one, and an empty operand is an error in ash ("bad
        # number") that takes the branch on the error status instead of
        # on a value.
        for flag in ("0", "", "true", "yes", "on", "1 "):
            r = start_jailbreak(flag)
            case("jailbreak_import_allow_private %r exports nothing" % flag,
                 "JAILBREAK_IMPORT_ALLOW_PRIVATE" not in r.procd,
                 "procd params: %r" % (r.procd,))
            case("jailbreak_import_allow_private %r leaves stderr clean" % flag,
                 r.returncode == 0 and r.stderr.strip() == "",
                 "exit %d, stderr %r" % (r.returncode, r.stderr[-200:]))

        # 9f. The three agy options reach procd as AGY_PATH,
        # AGY_ACP_DATA_DIR and AGY_ACP_POOL, and only when the operator
        # names them. The ACP executor reads AGY_PATH and AGY_ACP_DATA_DIR
        # from the environment (acp/agy/turn.go, acp/agy/agy_acp.go) and
        # falls back to the image's own binary and state directory while
        # either is empty or absent, so empty — the packaged default —
        # exports nothing and keeps those defaults. The pool kill switch is
        # the opposite shape (pool.go: "0" or "false" disables it, the pool
        # runs otherwise), so only a disabled option exports anything:
        # AGY_ACP_POOL=false. A value the guard refuses is exported nowhere,
        # so the page can never show a stored setting the service drops.
        # Self-contained recorder, the same shape as the Azure block above.
        agy_strings = (
            ("agy_path", "AGY_PATH"),
            ("agy_acp_data_dir", "AGY_ACP_DATA_DIR"),
        )

        def start_agy(option, value):
            captured = os.path.join(tmp, "procd_agy.log")
            open(captured, "w").close()
            injected = (
                "CFG_enabled=1\n"
                "CFG_port=20130\n"
                "CFG_host=''\n"
                "CFG_data_dir=" + sh_path(data_dir) + "\n"
                "CFG_auto_update=0\n"
                "CFG_jwt_secret=''\n"
                "CFG_log_level=info\n"
                "CFG_healthcheck=0\n"
                "CFG_open_lan=0\n"
                "CFG_" + option + "=" + shquote(value) + "\n"
            )
            recorder = ("procd_set_param() { printf '%s\\n' \"$*\" >> \""
                        + sh_path(captured) + "\"; }\n")
            path = os.path.join(tmp, "start_agy.sh")
            write(path, prelude + recorder + injected + retarget(body)
                  + "\nstart_service\n")
            # A private LOGGER_FILE: the refusal cases below drive values
            # the guard logs, and those lines must not land in the shared
            # log — the log_file case counts every "not an absolute path"
            # line the whole run wrote, and agy's guard names the same
            # spelling.
            agy_env = dict(env)
            agy_env["LOGGER_FILE"] = os.path.join(tmp, "agy_logger.log")
            r = run([sh, path], agy_env, cwd=tmp)
            r.procd = open(captured).read()
            return r

        for option, env_name in agy_strings:
            # Empty is the packaged default and exports nothing: an empty
            # variable in the environment is not the same contract as an
            # unset one, because a page that cleared its field leaves a
            # set-but-empty value behind where an unset one keeps the
            # image's own path.
            r = start_agy(option, "")
            case("%s '' exports nothing" % option,
                 env_name not in r.procd,
                 "procd params: %r" % (r.procd,))
            case("%s '' does not abort start" % option,
                 r.returncode == 0 and r.stderr.strip() == "",
                 "exit %d, stderr %r" % (r.returncode, r.stderr[-200:]))
        # The export is opt-in because the gateway resolves each path
        # against the image it runs on, so a relative value is refused
        # whole rather than resolved against a cwd that is / under procd —
        # the same refusal rule log_file and db_path carry.
        for option, env_name in agy_strings:
            for good in ('/opt/agy/agy', '/mnt/sda1/agy-acp'):
                r = start_agy(option, good)
                case("%s (%s) is exported" % (option, good),
                     ("env %s=%s" % (env_name, good)) in r.procd,
                     "procd params: %r" % (r.procd,))
            for bad in ('opt/agy/agy', './agy'):
                r = start_agy(option, bad)
                case("%s (%r) exports nothing" % (option, bad),
                     env_name not in r.procd
                     and r.returncode == 0 and r.stderr.strip() == "",
                     "procd params: %r, exit %d, stderr %r"
                     % (r.procd, r.returncode, r.stderr[-200:]))
        # The pool kill switch: the gateway disables the pool on "0" or
        # "false", so only a disabled option exports anything and every
        # other state leaves the pool the gateway ships with running. The
        # read is an arithmetic compare, so this is the same guard every
        # boolean option in the file carries: a present-but-empty option is
        # a value, not an absent one, and an empty operand is an error in
        # ash ("bad number") that takes the branch on the error status.
        r = start_agy("agy_acp_pool", "0")
        case("agy_acp_pool 0 becomes AGY_ACP_POOL=false",
             "env AGY_ACP_POOL=false" in r.procd,
             "procd params: %r" % (r.procd,))
        case("agy_acp_pool 0 does not abort start",
             r.returncode == 0 and r.stderr.strip() == "",
             "exit %d, stderr %r" % (r.returncode, r.stderr[-200:]))
        for flag in ("1", "", "true", "yes", "on", "1 "):
            r = start_agy("agy_acp_pool", flag)
            case("agy_acp_pool %r exports nothing" % flag,
                 "AGY_ACP_POOL" not in r.procd,
                 "procd params: %r" % (r.procd,))
            case("agy_acp_pool %r leaves stderr clean" % flag,
                 r.returncode == 0 and r.stderr.strip() == "",
                 "exit %d, stderr %r" % (r.returncode, r.stderr[-200:]))

        # 9h. the six OAuth app override pairs for CodeBuddy (CN and INTL)
        # and Cline reach procd as CODEBUDDY_CN_OAUTH_CLIENT_ID /
        # CODEBUDDY_CN_OAUTH_CLIENT_SECRET, CODEBUDDY_INTL_OAUTH_CLIENT_ID /
        # CODEBUDDY_INTL_OAUTH_CLIENT_SECRET and CLINE_OAUTH_CLIENT_ID /
        # CLINE_OAUTH_CLIENT_SECRET, and only when set. The gateway reads each
        # with envOr (providers/oauth.go) and keeps the packaged app while the
        # value is empty, so "unset" is the state every box ships in: an empty
        # option exports nothing rather than an empty variable. Both halves
        # are plain strings handed to the token exchange verbatim, so the one
        # bound is length. Self-contained recorder, the same shape as the
        # antigravity block above.
        codebuddy_cline_vars = (
            ("codebuddy_cn_oauth_client_id",
             "CODEBUDDY_CN_OAUTH_CLIENT_ID",
             "cb-cn-client-id-5f3c9a"),
            ("codebuddy_cn_oauth_client_secret",
             "CODEBUDDY_CN_OAUTH_CLIENT_SECRET",
             "cb-cn-secret-9d1e7b4a2f"),
            ("codebuddy_intl_oauth_client_id",
             "CODEBUDDY_INTL_OAUTH_CLIENT_ID",
             "cb-intl-client-id-71ab08"),
            ("codebuddy_intl_oauth_client_secret",
             "CODEBUDDY_INTL_OAUTH_CLIENT_SECRET",
             "cb-intl-secret-3c6e19d0a8"),
            ("cline_oauth_client_id",
             "CLINE_OAUTH_CLIENT_ID",
             "cline-client-id-2b7f4e"),
            ("cline_oauth_client_secret",
             "CLINE_OAUTH_CLIENT_SECRET",
             "cline-secret-8a1c35b9d0"),
        )

        def start_codebuddy_cline(option, value):
            captured = os.path.join(tmp, "procd_codebuddy_cline.log")
            open(captured, "w").close()
            injected = (
                "CFG_enabled=1\n"
                "CFG_port=20130\n"
                "CFG_host=''\n"
                "CFG_data_dir=" + sh_path(data_dir) + "\n"
                "CFG_auto_update=0\n"
                "CFG_jwt_secret=''\n"
                "CFG_log_level=info\n"
                "CFG_healthcheck=0\n"
                "CFG_open_lan=0\n"
                "CFG_" + option + "=" + shquote(value) + "\n"
            )
            recorder = ("procd_set_param() { printf '%s\\n' \"$*\" >> \""
                        + sh_path(captured) + "\"; }\n")
            path = os.path.join(tmp, "start_codebuddy_cline.sh")
            write(path, prelude + recorder + injected + retarget(body)
                  + "\nstart_service\n")
            r = run([sh, path], env, cwd=tmp)
            r.procd = open(captured).read()
            return r

        for option, env_name, value in codebuddy_cline_vars:
            # A value an operator would actually paste: a provider-issued
            # client id or client secret.
            r = start_codebuddy_cline(option, value)
            case("%s becomes %s" % (option, env_name),
                 ("env %s=%s" % (env_name, value)) in r.procd,
                 "procd params: %r" % (r.procd,))
            case("%s does not abort start" % option,
                 r.returncode == 0 and r.stderr.strip() == "",
                 "exit %d, stderr %r" % (r.returncode, r.stderr[-200:]))
            # The default: empty exports nothing. The gateway takes the
            # packaged app while the variable is absent, so the export keeps
            # the two states distinct — a deliberately blanked option keeps
            # the packaged app exactly as an absent option does.
            r = start_codebuddy_cline(option, "")
            case("empty %s exports nothing" % option,
                 env_name not in r.procd,
                 "procd params: %r" % (r.procd,))
            case("empty %s does not abort start" % option,
                 r.returncode == 0 and r.stderr.strip() == "",
                 "exit %d, stderr %r" % (r.returncode, r.stderr[-200:]))
            # The bound: 256 bytes is longer than any app credential, so a
            # longer value is a pasted blob, refused whole and logged naming
            # the option instead of reaching the token exchange.
            open(logger_file, "w").close()
            r = start_codebuddy_cline(option, "x" * 257)
            case("a %s longer than 256 bytes exports nothing" % option,
                 env_name not in r.procd,
                 "procd params: %r" % (r.procd,))
            case("a long %s is logged and does not abort start" % option,
                 r.returncode == 0 and r.stderr.strip() == ""
                 and "is longer than 256 bytes" in open(logger_file).read(),
                 "exit %d, stderr %r, logger %r"
                 % (r.returncode, r.stderr[-200:],
                    open(logger_file).read()[-200:]))

        # 9h. minimax_headers_timeout_ms reaches procd as
        # MINIMAX_CODE_RESPONSE_HEADERS_TIMEOUT_MS, and only for a whole
        # number of milliseconds: the MiniMax Code lanes hold response
        # headers until generation finishes (constants/transport.go), so an
        # operator raises the wait for those two regions with it. Zero, empty
        # and non-numeric all mean "use the gateway default" and export
        # nothing, which is the same contract every timeout option in this
        # file carries. Self-contained recorder, the same shape as the
        # Azure and agy blocks above.

        def start_minimax(value):
            captured = os.path.join(tmp, "procd_minimax.log")
            open(captured, "w").close()
            injected = (
                "CFG_enabled=1\n"
                "CFG_port=20130\n"
                "CFG_host=''\n"
                "CFG_data_dir=" + sh_path(data_dir) + "\n"
                "CFG_auto_update=0\n"
                "CFG_jwt_secret=''\n"
                "CFG_log_level=info\n"
                "CFG_healthcheck=0\n"
                "CFG_open_lan=0\n"
                "CFG_minimax_headers_timeout_ms=" + shquote(value) + "\n"
            )
            recorder = ("procd_set_param() { printf '%s\\n' \"$*\" >> \""
                        + sh_path(captured) + "\"; }\n")
            path = os.path.join(tmp, "start_minimax.sh")
            write(path, prelude + recorder + injected + retarget(body)
                  + "\nstart_service\n")
            r = run([sh, path], dict(env), cwd=tmp)
            r.procd = open(captured).read()
            return r

        for value in ("", "0"):
            r = start_minimax(value)
            case("minimax_headers_timeout_ms %r exports nothing" % value,
                 "MINIMAX_CODE_RESPONSE_HEADERS_TIMEOUT_MS" not in r.procd,
                 "procd params: %r" % (r.procd,))
            case("minimax_headers_timeout_ms %r does not abort start" % value,
                 r.returncode == 0 and r.stderr.strip() == "",
                 "exit %d, stderr %r" % (r.returncode, r.stderr[-200:]))
        r = start_minimax("lots")
        case("a non-numeric minimax_headers_timeout_ms exports nothing",
             "MINIMAX_CODE_RESPONSE_HEADERS_TIMEOUT_MS" not in r.procd,
             "procd params: %r" % (r.procd,))
        case("a non-numeric minimax_headers_timeout_ms does not abort start",
             r.returncode == 0 and r.stderr.strip() == "",
             "exit %d, stderr %r" % (r.returncode, r.stderr[-200:]))
        r = start_minimax("60000")
        case("minimax_headers_timeout_ms 60000 reaches the gateway",
             "env MINIMAX_CODE_RESPONSE_HEADERS_TIMEOUT_MS=60000" in r.procd,
             "procd params: %r" % (r.procd,))
        case("minimax_headers_timeout_ms 60000 does not abort start",
             r.returncode == 0 and r.stderr.strip() == "",
             "exit %d, stderr %r" % (r.returncode, r.stderr[-200:]))

        # 9g. the Cloudflare account id reaches procd as
        # CLOUDFLARE_ACCOUNT_ID, and only for the spelling Cloudflare's own
        # API takes: 32 hex characters. The gateway substitutes the value
        # into the {accountId} placeholder of a Cloudflare Workers AI
        # connection's transport baseUrl when the connection's own Account
        # ID field is empty (connections_config.go, media.go), and an empty
        # option is the state every box ships in - the dashboard field is
        # the primary spelling, this export is the fallback. Recorder:
        # the antigravity one above, called with the option name.

        r = start_antigravity("cloudflare_account_id",
                              "0af7c3d2e5b6489fa1c4d7e6b2f80913")
        case("a 32-hex cloudflare_account_id becomes CLOUDFLARE_ACCOUNT_ID",
             "env CLOUDFLARE_ACCOUNT_ID=0af7c3d2e5b6489fa1c4d7e6b2f80913" in r.procd,
             "procd params: %r" % (r.procd,))
        case("a 32-hex cloudflare_account_id does not abort start",
             r.returncode == 0 and r.stderr.strip() == "",
             "exit %d, stderr %r" % (r.returncode, r.stderr[-200:]))
        # Upper-case hex is the same value: Cloudflare prints an account id
        # in either case, and the charset test accepts both.
        r = start_antigravity("cloudflare_account_id",
                              "0AF7C3D2E5B6489FA1C4D7E6B2F80913")
        case("an upper-case hex cloudflare_account_id becomes CLOUDFLARE_ACCOUNT_ID",
             "env CLOUDFLARE_ACCOUNT_ID=0AF7C3D2E5B6489FA1C4D7E6B2F80913" in r.procd,
             "procd params: %r" % (r.procd,))
        # Everything else exports nothing, the way the other opt-in exports
        # behave: the empty default, a value carrying a byte outside the hex
        # alphabet, and a hex value that is not the 32 characters an account
        # id is. Each refusal is a log line, not an error, so the service
        # still starts with the option left out of its environment.
        for value in ("", "0af7c3d2e5b6489fa1c4d7e6b2f8091z",
                      "0af7c3d2e5b6489fa1c4d7e6b2f8091",
                      "0af7c3d2e5b6489fa1c4d7e6b2f809130"):
            r = start_antigravity("cloudflare_account_id", value)
            case("cloudflare_account_id %r exports nothing" % value,
                 "CLOUDFLARE_ACCOUNT_ID" not in r.procd,
                 "procd params: %r" % (r.procd,))
            case("cloudflare_account_id %r leaves stderr clean" % value,
                 r.returncode == 0 and r.stderr.strip() == "",
                 "exit %d, stderr %r" % (r.returncode, r.stderr[-200:]))

        # 9h. the prompt-injection guard is the one option that ships on, and
        # the gateway reads it inverted: internal/app/params.go's
        # NoInjectionGuard = INJECTION_GUARD_DISABLED == "true", so the export
        # happens only on injection_guard=0 and every other spelling leaves the
        # variable unset - the armed state every box ships in. A guard whose
        # off state exported nothing would leave documents the dashboard
        # retrieves steering the model with no case anywhere failing, so the
        # case below pins the one direction that must carry. Self-contained
        # recorder, the same shape as the plain-HTTP block above.

        def start_guard(value):
            captured = os.path.join(tmp, "procd_guard.log")
            open(captured, "w").close()
            injected = (
                "CFG_enabled=1\n"
                "CFG_port=20130\n"
                "CFG_host=''\n"
                "CFG_data_dir=" + sh_path(data_dir) + "\n"
                "CFG_auto_update=0\n"
                "CFG_jwt_secret=''\n"
                "CFG_log_level=info\n"
                "CFG_healthcheck=0\n"
                "CFG_open_lan=0\n"
                "CFG_injection_guard=" + shquote(value) + "\n"
            )
            recorder = ("procd_set_param() { printf '%s\\n' \"$*\" >> \""
                        + sh_path(captured) + "\"; }\n")
            path = os.path.join(tmp, "start_guard.sh")
            write(path, prelude + recorder + injected + retarget(body)
                  + "\nstart_service\n")
            r = run([sh, path], env, cwd=tmp)
            r.procd = open(captured).read()
            return r

        r = start_guard("0")
        case("injection_guard 0 exports INJECTION_GUARD_DISABLED=true",
             "env INJECTION_GUARD_DISABLED=true" in r.procd,
             "procd params: %r" % (r.procd,))
        case("injection_guard 0 does not abort start",
             r.returncode == 0 and r.stderr.strip() == "",
             "exit %d, stderr %r" % (r.returncode, r.stderr[-200:]))
        # The default is on, so 1 exports nothing: the armed state is the
        # gateway's own, and an exported "false" would be a second spelling of
        # the same thing. Every other spelling is the default too - the read
        # is an arithmetic compare, so this is the same guard every boolean
        # option in the file carries: a present-but-empty option is a value,
        # not an absent one, and an empty or non-boolean operand is an error
        # in ash ("bad number") that takes the branch on the error status
        # instead of on a value. A trailing-space "0 " is not 0: a value the
        # guard maps to the default must not disable the guard.
        for flag in ("1", "", "true", "yes", "on", "0 "):
            r = start_guard(flag)
            case("injection_guard %r exports nothing" % flag,
                 "INJECTION_GUARD_DISABLED" not in r.procd,
                 "procd params: %r" % (r.procd,))
            case("injection_guard %r leaves stderr clean" % flag,
                 r.returncode == 0 and r.stderr.strip() == "",
                 "exit %d, stderr %r" % (r.returncode, r.stderr[-200:]))

        # 9h. the two ZCode plan settings reach procd as ZCODE_OAUTH_ORIGIN
        # and ZCODE_PLAN_JWT, and only when the operator names them. The
        # device-code OAuth flow reads ZCODE_OAUTH_ORIGIN as the base of the
        # z.ai endpoints it calls (handlers/oauth/zcode_device.go:
        # zcodeOAuthOrigin, defaulting to https://zcode.z.ai while the
        # variable is empty or absent), and the executor reads ZCODE_PLAN_JWT
        # as the bearer token it sends when no dashboard connection carries
        # one (executor/zcode.go: zcodeResolveJWT). Both default to empty and
        # export nothing, so a fresh box keeps the gateway's own origin and
        # the "add a zcode connection via the dashboard" answer - which is
        # what an unset variable already means to the gateway.
        # zcode_oauth_origin is an origin, the same rule base_url carries:
        # http:// or https:// and a host charset, no path, no whitespace. The
        # plan JWT is an opaque bearer token the executor writes into an
        # Authorization header verbatim (zcodeDoRequest:
        # headers["authorization"] = "Bearer " + jwt), so its only guard is
        # the magnitude bound every other secret in this file carries.
        # Self-contained recorder, the antigravity one's shape with a
        # private LOGGER_FILE: the refusals log a line naming the value, and
        # that text must not land in the shared log other cases count.
        zcode_strings = (
            ("zcode_oauth_origin", "ZCODE_OAUTH_ORIGIN"),
            ("zcode_plan_jwt", "ZCODE_PLAN_JWT"),
        )
        zcode_logger = os.path.join(tmp, "zcode_logger.log")

        def start_zcode(option, value):
            captured = os.path.join(tmp, "procd_zcode.log")
            open(captured, "w").close()
            injected = (
                "CFG_enabled=1\n"
                "CFG_port=20130\n"
                "CFG_host=''\n"
                "CFG_data_dir=" + sh_path(data_dir) + "\n"
                "CFG_auto_update=0\n"
                "CFG_jwt_secret=''\n"
                "CFG_log_level=info\n"
                "CFG_healthcheck=0\n"
                "CFG_open_lan=0\n"
                "CFG_" + option + "=" + shquote(value) + "\n"
            )
            recorder = ("procd_set_param() { printf '%s\\n' \"$*\" >> \""
                        + sh_path(captured) + "\"; }\n")
            path = os.path.join(tmp, "start_zcode.sh")
            write(path, prelude + recorder + injected + retarget(body)
                  + "\nstart_service\n")
            zcode_env = dict(env)
            zcode_env["LOGGER_FILE"] = zcode_logger
            r = run([sh, path], zcode_env, cwd=tmp)
            r.procd = open(captured).read()
            return r

        for option, env_name in zcode_strings:
            # The default: empty exports nothing. The gateway keeps its own
            # packaged value while the variable is absent, and an empty
            # variable would be read the same way - the export keeps the
            # two states distinct.
            r = start_zcode(option, "")
            case("%s '' exports nothing" % option,
                 env_name not in r.procd,
                 "procd params: %r" % (r.procd,))
            case("%s '' does not abort start" % option,
                 r.returncode == 0 and r.stderr.strip() == "",
                 "exit %d, stderr %r" % (r.returncode, r.stderr[-200:]))
        # The origin's own values, and the refusals: the scheme arm, an
        # empty host, a path, and a value carrying a byte an origin may not.
        for good in ('https://zcode.z.ai', 'http://127.0.0.1:8443',
                     'https://zai.example.com'):
            r = start_zcode("zcode_oauth_origin", good)
            case("zcode_oauth_origin (%s) becomes ZCODE_OAUTH_ORIGIN" % good,
                 ("env ZCODE_OAUTH_ORIGIN=%s" % good) in r.procd,
                 "procd params: %r" % (r.procd,))
        for bad in ('zcode.z.ai', 'ftp://zcode.z.ai', 'http://',
                    'http://zcode.z.ai/api/v1', 'http://zcode z.ai'):
            r = start_zcode("zcode_oauth_origin", bad)
            case("zcode_oauth_origin (%r) exports nothing" % bad,
                 "ZCODE_OAUTH_ORIGIN" not in r.procd
                 and r.returncode == 0 and r.stderr.strip() == "",
                 "procd params: %r, exit %d, stderr %r"
                 % (r.procd, r.returncode, r.stderr[-200:]))
        open(zcode_logger, "w").close()
        r = start_zcode("zcode_oauth_origin", "zcode.z.ai")
        zcode_logged = open(zcode_logger).read()
        case("a refused zcode_oauth_origin is logged, naming the value",
             "zcode.z.ai" in zcode_logged
             and "is not an http(s) origin" in zcode_logged,
             "logger: %r" % (zcode_logged,))
        # The plan JWT is an opaque bearer token: the shape a device flow
        # hands back, exported verbatim.
        jwt_value = "eyJhbGciOiJIUzI1NiJ9.eyJ1c2VyX2lkIjoiMTIzNDU2In0.abc123def456"
        r = start_zcode("zcode_plan_jwt", jwt_value)
        case("zcode_plan_jwt (a plan JWT) becomes ZCODE_PLAN_JWT",
             ("env ZCODE_PLAN_JWT=%s" % jwt_value) in r.procd,
             "procd params: %r" % (r.procd,))
        case("zcode_plan_jwt does not abort start",
             r.returncode == 0 and r.stderr.strip() == "",
             "exit %d, stderr %r" % (r.returncode, r.stderr[-200:]))
        # The bound: 256 bytes is longer than any plan JWT, so a longer
        # value is a pasted blob, refused whole and logged.
        open(zcode_logger, "w").close()
        r = start_zcode("zcode_plan_jwt", "x" * 257)
        case("a zcode_plan_jwt longer than 256 bytes exports nothing",
             "ZCODE_PLAN_JWT" not in r.procd,
             "procd params: %r" % (r.procd,))
        case("a long zcode_plan_jwt is logged and does not abort start",
             r.returncode == 0 and r.stderr.strip() == ""
             and "is longer than 256 bytes" in open(zcode_logger).read(),
             "exit %d, stderr %r, logger %r"
             % (r.returncode, r.stderr[-200:],
                open(zcode_logger).read()[-200:]))

        # 9h. the MITM root CA installer's kill switch reaches procd as
        # NO_INSTALL_CA, and only when the operator asks for it. The gateway
        # generates its MITM root CA either way (EnsureRootCA,
        # mitm/cert.go) and skips only the system trust store step, which on
        # Linux copies the certificate into /usr/local/share/ca-certificates
        # and runs update-ca-certificates under sudo — a directory and a
        # command a router does not have, so the attempt fails every boot and
        # prints a warning for a step that cannot succeed here. The gateway
        # compares the variable against the exact "1" (cert.go), so the
        # export is the literal 1 and the default is on: no export leaves the
        # install in place. Self-contained recorder, the same shape as the
        # jailbreak block above.

        def start_no_install_ca(value):
            captured = os.path.join(tmp, "procd_no_install_ca.log")
            open(captured, "w").close()
            injected = (
                "CFG_enabled=1\n"
                "CFG_port=20130\n"
                "CFG_host=''\n"
                "CFG_data_dir=" + sh_path(data_dir) + "\n"
                "CFG_auto_update=0\n"
                "CFG_jwt_secret=''\n"
                "CFG_log_level=info\n"
                "CFG_healthcheck=0\n"
                "CFG_open_lan=0\n"
                "CFG_no_install_ca=" + shquote(value) + "\n"
            )
            recorder = ("procd_set_param() { printf '%s\\n' \"$*\" >> \""
                        + sh_path(captured) + "\"; }\n")
            path = os.path.join(tmp, "start_no_install_ca.sh")
            write(path, prelude + recorder + injected + retarget(body)
                  + "\nstart_service\n")
            r = run([sh, path], env, cwd=tmp)
            r.procd = open(captured).read()
            return r

        r = start_no_install_ca("1")
        case("no_install_ca 1 becomes NO_INSTALL_CA=1",
             "env NO_INSTALL_CA=1" in r.procd,
             "procd params: %r" % (r.procd,))
        case("no_install_ca 1 does not abort start",
             r.returncode == 0 and r.stderr.strip() == "",
             "exit %d, stderr %r" % (r.returncode, r.stderr[-200:]))
        # The default and every other spelling export nothing: the gateway
        # compares against the exact "1", so anything else leaves the install
        # in place. The read is an arithmetic compare, so this is the same
        # guard every boolean option in the file carries: a present-but-empty
        # option is a value, not an absent one, and an empty operand is an
        # error in ash ("bad number") that takes the branch on the error
        # status instead of on a value.
        for flag in ("0", "", "true", "yes", "on", "1 "):
            r = start_no_install_ca(flag)
            case("no_install_ca %r exports nothing" % flag,
                 "NO_INSTALL_CA" not in r.procd,
                 "procd params: %r" % (r.procd,))
            case("no_install_ca %r leaves stderr clean" % flag,
                 r.returncode == 0 and r.stderr.strip() == "",
                 "exit %d, stderr %r" % (r.returncode, r.stderr[-200:]))

        # 9i. The seven OAuth app override pairs reach procd as
        # <PROVIDER>_OAUTH_CLIENT_ID / <PROVIDER>_OAUTH_CLIENT_SECRET, and
        # only when set: the gateway reads each with os.Getenv
        # (providers/oauth.go: codex, github, gemini-cli, xai, qoder,
        # qoder-cn, qoder-team) and keeps the app it ships with while the
        # variable is empty or absent, so empty — the packaged default —
        # exports nothing and the gateway's own app stays in use. A pasted
        # blob is refused whole: no OAuth app credential is anywhere near
        # 256 bytes, so that is the one bound. Self-contained recorder, the
        # same shape as the Azure block above.
        oauth_vars = (
            ("codex_oauth_client_id", "CODEX_OAUTH_CLIENT_ID"),
            ("codex_oauth_client_secret", "CODEX_OAUTH_CLIENT_SECRET"),
            ("github_oauth_client_id", "GITHUB_OAUTH_CLIENT_ID"),
            ("github_oauth_client_secret", "GITHUB_OAUTH_CLIENT_SECRET"),
            ("gemini_cli_oauth_client_id", "GEMINI_CLI_OAUTH_CLIENT_ID"),
            ("gemini_cli_oauth_client_secret",
             "GEMINI_CLI_OAUTH_CLIENT_SECRET"),
            ("xai_oauth_client_id", "XAI_OAUTH_CLIENT_ID"),
            ("xai_oauth_client_secret", "XAI_OAUTH_CLIENT_SECRET"),
            ("qoder_oauth_client_id", "QODER_OAUTH_CLIENT_ID"),
            ("qoder_oauth_client_secret", "QODER_OAUTH_CLIENT_SECRET"),
            ("qoder_cn_oauth_client_id", "QODER_CN_OAUTH_CLIENT_ID"),
            ("qoder_cn_oauth_client_secret", "QODER_CN_OAUTH_CLIENT_SECRET"),
            ("qoder_team_oauth_client_id", "QODER_TEAM_OAUTH_CLIENT_ID"),
            ("qoder_team_oauth_client_secret",
             "QODER_TEAM_OAUTH_CLIENT_SECRET"),
        )

        def start_oauth(option, value):
            captured = os.path.join(tmp, "procd_oauth.log")
            open(captured, "w").close()
            injected = (
                "CFG_enabled=1\n"
                "CFG_port=20130\n"
                "CFG_host=''\n"
                "CFG_data_dir=" + sh_path(data_dir) + "\n"
                "CFG_auto_update=0\n"
                "CFG_jwt_secret=''\n"
                "CFG_log_level=info\n"
                "CFG_healthcheck=0\n"
                "CFG_open_lan=0\n"
                "CFG_" + option + "=" + shquote(value) + "\n"
            )
            recorder = ("procd_set_param() { printf '%s\\n' \"$*\" >> \""
                        + sh_path(captured) + "\"; }\n")
            path = os.path.join(tmp, "start_oauth.sh")
            write(path, prelude + recorder + injected + retarget(body)
                  + "\nstart_service\n")
            r = run([sh, path], env, cwd=tmp)
            r.procd = open(captured).read()
            return r

        for option, env_name in oauth_vars:
            # A value an operator would actually paste: an issued app id and
            # its secret.
            value = ("app-1234567890abcdef.apps.googleusercontent.com"
                     if env_name.endswith("_ID") else "GOCSPX...alue")
            r = start_oauth(option, value)
            case("%s becomes %s" % (option, env_name),
                 ("env %s=%s" % (env_name, value)) in r.procd,
                 "procd params: %r" % (r.procd,))
            case("%s does not abort start" % option,
                 r.returncode == 0 and r.stderr.strip() == "",
                 "exit %d, stderr %r" % (r.returncode, r.stderr[-200:]))
            # The default: empty exports nothing. The gateway keeps its
            # packaged app while the variable is absent, and an empty
            # variable would be read the same way — the export keeps the
            # two states distinct so a deliberately blanked option keeps
            # the gateway's own app exactly as an absent option does.
            r = start_oauth(option, "")
            case("empty %s exports nothing" % option,
                 env_name not in r.procd,
                 "procd params: %r" % (r.procd,))
            case("empty %s does not abort start" % option,
                 r.returncode == 0 and r.stderr.strip() == "",
                 "exit %d, stderr %r" % (r.returncode, r.stderr[-200:]))
            # The one bound: no OAuth app credential is anywhere near 256
            # bytes, so a pasted blob that long is refused whole and logged
            # rather than exported.
            r = start_oauth(option, "a" * 257)
            case("%s past 256 bytes exports nothing" % option,
                 env_name not in r.procd
                 and r.returncode == 0 and r.stderr.strip() == "",
                 "procd params: %r, exit %d, stderr %r"
                 % (r.procd, r.returncode, r.stderr[-200:]))

        # 9h. The two Kiro executor settings reach procd as
        # KIRO_CREATE_RESPONSE and KIRO_INTEGRITY_GATE, and only when they
        # name a value the executor itself enumerates. The mode is read from
        # NINEROUTER_KIRO_CREATE_RESPONSE then KIRO_CREATE_RESPONSE and
        # anything outside {always, off} is mapped back to the executor's
        # own default, auto (kiro_createresponse.go); the integrity gate is
        # read from KIRO_INTEGRITY_GATE and stays on unless the value names
        # one of the executor's own off words (kiro_normalize.go). Empty —
        # the packaged default — exports nothing for either, and a value the
        # executor would silently map to its default exports nothing too:
        # a variable that looks set and means the default is what this
        # refuses. Self-contained recorder, the same shape as the Azure
        # block above.
        kiro_strings = (
            ("kiro_create_response", "KIRO_CREATE_RESPONSE",
             ("auto", "always", "off")),
            ("kiro_integrity_gate", "KIRO_INTEGRITY_GATE",
             ("off", "0", "false", "no", "disabled")),
        )

        def start_kiro(option, value):
            captured = os.path.join(tmp, "procd_kiro.log")
            open(captured, "w").close()
            injected = (
                "CFG_enabled=1\n"
                "CFG_port=20130\n"
                "CFG_host=''\n"
                "CFG_data_dir=" + sh_path(data_dir) + "\n"
                "CFG_auto_update=0\n"
                "CFG_jwt_secret=''\n"
                "CFG_log_level=info\n"
                "CFG_healthcheck=0\n"
                "CFG_open_lan=0\n"
                "CFG_" + option + "=" + shquote(value) + "\n"
            )
            recorder = ("procd_set_param() { printf '%s\\n' \"$*\" >> \""
                        + sh_path(captured) + "\"; }\n")
            path = os.path.join(tmp, "start_kiro.sh")
            write(path, prelude + recorder + injected + retarget(body)
                  + "\nstart_service\n")
            r = run([sh, path], env, cwd=tmp)
            r.procd = open(captured).read()
            return r

        for option, env_name, enumerated in kiro_strings:
            # Empty is the packaged default and exports nothing: an empty
            # variable in the environment is not the same contract as an
            # unset one, the way every "only when set" sibling reads it.
            r = start_kiro(option, "")
            case("%s '' exports nothing" % option,
                 env_name not in r.procd,
                 "procd params: %r" % (r.procd,))
            case("%s '' does not abort start" % option,
                 r.returncode == 0 and r.stderr.strip() == "",
                 "exit %d, stderr %r" % (r.returncode, r.stderr[-200:]))
            # Every value the executor enumerates is exported verbatim.
            for value in enumerated:
                r = start_kiro(option, value)
                case("%s (%s) is exported" % (option, value),
                     ("env %s=%s" % (env_name, value)) in r.procd,
                     "procd params: %r" % (r.procd,))
                case("%s (%s) does not abort start" % (option, value),
                     r.returncode == 0 and r.stderr.strip() == "",
                     "exit %d, stderr %r" % (r.returncode, r.stderr[-200:]))
            # A value outside the executor's own set exports nothing: the
            # executor maps it to its default, so exporting it would be a
            # setting that looks chosen and means the default. The gateway
            # lowercases its own read, so a capitalised spelling is one of
            # those values here.
            for bad in ("sometimes", "on", "Always"):
                r = start_kiro(option, bad)
                case("%s (%r) exports nothing" % (option, bad),
                     env_name not in r.procd
                     and r.returncode == 0 and r.stderr.strip() == "",
                     "procd params: %r, exit %d, stderr %r"
                     % (r.procd, r.returncode, r.stderr[-200:]))

        # 9h. the force-fallback switch reaches procd as
        # FORCE_FALLBACK_ON_ALL_UNAVAILABLE in BOTH states, because the
        # gateway enables the fallback reply only on the spelling "true"
        # (handlers/chat/force_fallback.go: EqualFold) and treats "false"
        # the same as an unset variable: every provider unavailable
        # answers the fallback message only when the variable spells
        # "true". '1' exports "true" and '0' exports "false", the same
        # two-way shape AUTO_UPDATE above carries. A value the guard
        # refuses — present-but-empty included — reads as the default
        # (false), and the arithmetic read is guarded so a value outside
        # the boolean set is an option value, not a shell error that
        # happens to land on the branch. Self-contained recorder, the
        # same shape as the plain-HTTP block above.

        def start_fb(value):
            captured = os.path.join(tmp, "procd_fb.log")
            open(captured, "w").close()
            injected = (
                "CFG_enabled=1\n"
                "CFG_port=20130\n"
                "CFG_host=''\n"
                "CFG_data_dir=" + sh_path(data_dir) + "\n"
                "CFG_auto_update=0\n"
                "CFG_jwt_secret=''\n"
                "CFG_log_level=info\n"
                "CFG_healthcheck=0\n"
                "CFG_open_lan=0\n"
                "CFG_force_fallback=" + shquote(value) + "\n"
            )
            recorder = ("procd_set_param() { printf '%s\\n' \"$*\" >> \""
                        + sh_path(captured) + "\"; }\n")
            path = os.path.join(tmp, "start_fb.sh")
            write(path, prelude + recorder + injected + retarget(body)
                  + "\nstart_service\n")
            r = run([sh, path], env, cwd=tmp)
            r.procd = open(captured).read()
            return r

        for value, exported in (("1", "true"), ("0", "false")):
            r = start_fb(value)
            case("force_fallback %s becomes "
                 "FORCE_FALLBACK_ON_ALL_UNAVAILABLE=%s" % (value, exported),
                 ("env FORCE_FALLBACK_ON_ALL_UNAVAILABLE=%s" % exported)
                 in r.procd,
                 "procd params: %r" % (r.procd,))
            case("force_fallback %s does not abort start" % value,
                 r.returncode == 0 and r.stderr.strip() == "",
                 "exit %d, stderr %r" % (r.returncode, r.stderr[-200:]))
        # The default is off, and the ''|*[!01]* guard is what keeps a
        # present-but-empty or non-boolean option out of the arithmetic
        # compare below: a value outside the set reads as the default
        # (false), and the service still starts.
        for flag in ("", "true", "yes", "on", "1 "):
            r = start_fb(flag)
            case("force_fallback %r becomes "
                 "FORCE_FALLBACK_ON_ALL_UNAVAILABLE=false" % flag,
                 "env FORCE_FALLBACK_ON_ALL_UNAVAILABLE=false" in r.procd,
                 "procd params: %r" % (r.procd,))
            case("force_fallback %r leaves stderr clean" % flag,
                 r.returncode == 0 and r.stderr.strip() == "",
                 "exit %d, stderr %r" % (r.returncode, r.stderr[-200:]))

        # 9. 9router-go-feed: the https preflight.

        # 9g. the GitHub token the jailbreak importer and the skills search
        # send as Authorization: Bearer $GITHUB_TOKEN and procd exports it as GITHUB_TOKEN, and
        # only when the option holds one. Both call sites read the variable
        # with the gateway's own TrimSpace (jailbreak_import.go:85,
        # skills_search.go:126) to leave the anonymous
        # 60-requests-per-hour quota, so empty — the default — exports
        # nothing: a variable the operator believes is in force is the
        # failure this guards, because a page that cleared its field leaves
        # an empty value behind and an empty bearer authenticates nothing.
        # A token is one word of the token alphabet — letters, digits, '.',
        # '_' and '-' — no longer than 256 bytes, so a value carrying a
        # byte outside it, or one past that length, is refused with a log
        # line instead of exported as a credential that 401s on every call.
        # Self-contained recorder, the same shape as the blocks above.

        def start_github(value):
            captured = os.path.join(tmp, "procd_github.log")
            open(captured, "w").close()
            injected = (
                "CFG_enabled=1\n"
                "CFG_port=20130\n"
                "CFG_host=''\n"
                "CFG_data_dir=" + sh_path(data_dir) + "\n"
                "CFG_auto_update=0\n"
                "CFG_jwt_secret=0"
                "CFG_log_level=info\n"
                "CFG_healthcheck=0\n"
                "CFG_open_lan=0\n"
                "CFG_github_token=" + shquote(value) + "\n"
            )
            recorder = ("procd_set_param() { printf '%s\\n' \"$*\" >> \""
                        + sh_path(captured) + "\"; }\n")
            path = os.path.join(tmp, "start_github.sh")
            write(path, prelude + recorder + injected + retarget(body)
                  + "\nstart_service\n")
            r = run([sh, path], env, cwd=tmp)
            r.procd = open(captured).read()
            return r

        r = start_github("ghp_" + "a" * 36)
        case("a well-formed github_token becomes GITHUB_TOKEN",
             "env GITHUB_TOKEN=" in r.procd,
             "procd params: %r" % (r.procd,))
        case("a well-formed github_token does not abort start",
             r.returncode == 0 and r.stderr.strip() == "",
             "exit %d, stderr %r" % (r.returncode, r.stderr[-200:]))
        r = start_github("github_pat_" + "b" * 82)
        case("a fine-grained github_token is exported verbatim",
             ("env GITHUB_TOKEN=github_pat_" + "b" * 82) in r.procd,
             "procd params: %r" % (r.procd,))
        r = start_github("")
        case("empty github_token exports nothing",
             "GITHUB_TOKEN" not in r.procd,
             "procd params: %r" % (r.procd,))
        case("empty github_token does not abort start",
             r.returncode == 0 and r.stderr.strip() == "",
             "exit %d, stderr %r" % (r.returncode, r.stderr[-200:]))
        for bad in ("a" * 257,              # one byte over the ceiling
                    "ghp_" + "a" * 36 + " ",  # trailing whitespace
                    "ghp_" + "a" * 34 + "\t",  # a control byte
                    "ghp " + "a" * 36):     # a space inside the token
            r = start_github(bad)
            case("github_token %r exports nothing" % bad[:24],
                 "GITHUB_TOKEN" not in r.procd,
                 "procd params: %r" % (r.procd,))
            case("github_token %r does not abort start" % bad[:24],
                 r.returncode == 0 and r.stderr.strip() == "",
                 "exit %d, stderr %r" % (r.returncode, r.stderr[-200:]))

        # 9j. the pprof switch reaches procd as PPROF_ENABLED, and only when
        # the operator asks for it. The gateway registers /debug/pprof only
        # when the variable reads "true" case-insensitively
        # (handlers/router.go: EqualFold) — an endpoint that hands goroutine,
        # heap and CPU profiles to anyone who can reach the gateway, so the
        # default must stay unregistered: no export leaves the endpoint off,
        # the state every box ships in. Self-contained recorder, the same
        # shape as the no_install_ca block above.

        def start_pprof(value):
            captured = os.path.join(tmp, "procd_pprof.log")
            open(captured, "w").close()
            injected = (
                "CFG_enabled=1\n"
                "CFG_port=20130\n"
                "CFG_host=''\n"
                "CFG_data_dir=" + sh_path(data_dir) + "\n"
                "CFG_auto_update=0\n"
                "CFG_jwt_secret=''\n"
                "CFG_log_level=info\n"
                "CFG_healthcheck=0\n"
                "CFG_open_lan=0\n"
                "CFG_pprof=" + shquote(value) + "\n"
            )
            recorder = ("procd_set_param() { printf '%s\\n' \"$*\" >> \""
                        + sh_path(captured) + "\"; }\n")
            path = os.path.join(tmp, "start_pprof.sh")
            write(path, prelude + recorder + injected + retarget(body)
                  + "\nstart_service\n")
            r = run([sh, path], env, cwd=tmp)
            r.procd = open(captured).read()
            return r

        r = start_pprof("1")
        case("pprof 1 becomes PPROF_ENABLED=true",
             "env PPROF_ENABLED=true" in r.procd,
             "procd params: %r" % (r.procd,))
        case("pprof 1 does not abort start",
             r.returncode == 0 and r.stderr.strip() == "",
             "exit %d, stderr %r" % (r.returncode, r.stderr[-200:]))
        # The default and every other spelling export nothing: the gateway
        # compares against "true" case-insensitively, so anything else leaves
        # the endpoint unregistered. The read takes the shared ''|*[!01]*
        # guard every boolean option in the file carries: a present-but-empty
        # option is a value, not an absent one, and an empty operand is an
        # error in ash that takes the branch on the error status instead of
        # on a value.
        for flag in ("0", "", "true", "yes", "on", "1 "):
            r = start_pprof(flag)
            case("pprof %r exports nothing" % flag,
                 "PPROF_ENABLED" not in r.procd,
                 "procd params: %r" % (r.procd,))
            case("pprof %r leaves stderr clean" % flag,
                 r.returncode == 0 and r.stderr.strip() == "",
                 "exit %d, stderr %r" % (r.returncode, r.stderr[-200:]))

        # 9h. seat_attempt_budget_ms reaches procd as SEAT_ATTEMPT_BUDGET_MS,
        # and only for a positive whole number of milliseconds within the
        # 600000 ceiling: the gateway's seat retry loop reads a positive int
        # and falls back to its own default for everything else
        # (basechk/internal/proxy/retry.go, default 0), so 0 — the shipped
        # default — exports nothing rather than exporting a variable that
        # looks chosen and means the default. The numeric read takes the
        # shared ''|*[!0-9]* guard and the magnitude is bounded before the
        # range test, the same shape mem_limit carries. Self-contained
        # recorder, the same shape as the minimax block above.

        def start_seat(value):
            captured = os.path.join(tmp, "procd_seat.log")
            open(captured, "w").close()
            injected = (
                "CFG_enabled=1\n"
                "CFG_port=20130\n"
                "CFG_host=''\n"
                "CFG_data_dir=" + sh_path(data_dir) + "\n"
                "CFG_auto_update=0\n"
                "CFG_jwt_secret=''\n"
                "CFG_log_level=info\n"
                "CFG_healthcheck=0\n"
                "CFG_open_lan=0\n"
                "CFG_seat_attempt_budget_ms=" + shquote(value) + "\n"
            )
            recorder = ("procd_set_param() { printf '%s\\n' \"$*\" >> \""
                        + sh_path(captured) + "\"; }\n")
            path = os.path.join(tmp, "start_seat.sh")
            write(path, prelude + recorder + injected + retarget(body)
                  + "\nstart_service\n")
            r = run([sh, path], env, cwd=tmp)
            r.procd = open(captured).read()
            return r

        for value in ("", "0"):
            r = start_seat(value)
            case("seat_attempt_budget_ms %r exports nothing" % value,
                 "SEAT_ATTEMPT_BUDGET_MS" not in r.procd,
                 "procd params: %r" % (r.procd,))
            case("seat_attempt_budget_ms %r does not abort start" % value,
                 r.returncode == 0 and r.stderr.strip() == "",
                 "exit %d, stderr %r" % (r.returncode, r.stderr[-200:]))
        r = start_seat("abc")
        case("a non-numeric seat_attempt_budget_ms exports nothing",
             "SEAT_ATTEMPT_BUDGET_MS" not in r.procd,
             "procd params: %r" % (r.procd,))
        case("a non-numeric seat_attempt_budget_ms does not abort start",
             r.returncode == 0 and r.stderr.strip() == "",
             "exit %d, stderr %r" % (r.returncode, r.stderr[-200:]))
        r = start_seat("25000")
        case("seat_attempt_budget_ms 25000 reaches the gateway",
             "env SEAT_ATTEMPT_BUDGET_MS=25000" in r.procd,
             "procd params: %r" % (r.procd,))
        case("seat_attempt_budget_ms 25000 does not abort start",
             r.returncode == 0 and r.stderr.strip() == "",
             "exit %d, stderr %r" % (r.returncode, r.stderr[-200:]))
        # The ceiling: only positive values up to 600000 are exported, so a
        # value above it — and a paste longer than six digits, which the
        # length bound catches before the range test — is refused with a log
        # line naming the option instead of reaching the retry loop. Private
        # LOGGER_FILE: the refusal logs a line naming the value, and that
        # text must not land in the shared log other cases count.
        seat_logger = os.path.join(tmp, "seat_logger.log")

        def start_seat_logged(value):
            captured = os.path.join(tmp, "procd_seat_logged.log")
            open(captured, "w").close()
            injected = (
                "CFG_enabled=1\n"
                "CFG_port=20130\n"
                "CFG_host=''\n"
                "CFG_data_dir=" + sh_path(data_dir) + "\n"
                "CFG_auto_update=0\n"
                "CFG_jwt_secret=''\n"
                "CFG_log_level=info\n"
                "CFG_healthcheck=0\n"
                "CFG_open_lan=0\n"
                "CFG_seat_attempt_budget_ms=" + shquote(value) + "\n"
            )
            recorder = ("procd_set_param() { printf '%s\\n' \"$*\" >> \""
                        + sh_path(captured) + "\"; }\n")
            path = os.path.join(tmp, "start_seat_logged.sh")
            write(path, prelude + recorder + injected + retarget(body)
                  + "\nstart_service\n")
            seat_env = dict(env)
            seat_env["LOGGER_FILE"] = seat_logger
            r = run([sh, path], seat_env, cwd=tmp)
            r.procd = open(captured).read()
            return r

        open(seat_logger, "w").close()
        r = start_seat_logged("600001")
        case("seat_attempt_budget_ms above the 600000 ceiling exports nothing",
             "SEAT_ATTEMPT_BUDGET_MS" not in r.procd,
             "procd params: %r" % (r.procd,))
        case("an over-ceiling seat_attempt_budget_ms is logged",
             r.returncode == 0
             and "is above the 600000 ceiling" in open(seat_logger).read(),
             "exit %d, stderr %r, logger %r"
             % (r.returncode, r.stderr[-200:], open(seat_logger).read()[-200:]))
        r = start_seat("1234567")
        case("a seven-digit seat_attempt_budget_ms exports nothing",
             "SEAT_ATTEMPT_BUDGET_MS" not in r.procd,
             "procd params: %r" % (r.procd,))
        case("a seven-digit seat_attempt_budget_ms does not abort start",
             r.returncode == 0 and r.stderr.strip() == "",
             "exit %d, stderr %r" % (r.returncode, r.stderr[-200:]))

        # 9. 9router-go-feed: the https preflight.
        # The feed is https, and opkg needs a libustream provider plus a CA
        # bundle to fetch it. Without them `opkg update` fails with `SSL support
        # not available`, one command after the feed was registered, and nothing
        # points at the missing package.
        feed_path = os.path.join(tmp, "9router-go-feed")
        write(feed_path, retarget(open(os.path.join(src, "9router-go-feed")).read()))
        # `add` with no URL must fail and name the release page: the public
        # feed it used to default to is gone, and registering it anyway hands
        # the operator a feed that 404s on the next `opkg update`.
        r = run([sh, feed_path, "add"], env, cwd=tmp)
        case("feed add with no URL fails and names the release page",
             r.returncode != 0 and "releases" in r.stderr
             and not os.path.exists(feeds_conf),
             "rc: %s, stderr: %r, conf: %r" % (r.returncode, r.stderr[-200:],
                                               os.path.exists(feeds_conf)))
        # opkg fetches the `src/gz` URL itself, so a base with no scheme is
        # written verbatim today and the operator's next `opkg update` fails
        # with a fetch error that names neither the bad line nor the expected
        # form.
        r = run([sh, feed_path, "add", "feed.example.com/9router"], env, cwd=tmp)
        case("feed add with no scheme fails and writes nothing",
             r.returncode != 0 and "http://" in r.stderr
             and not os.path.exists(feeds_conf),
             "rc: %s, stderr: %r, conf: %r" % (r.returncode, r.stderr[-200:],
                                               os.path.exists(feeds_conf)))
        # A base pasted out of a browser carries a trailing slash. The arch is
        # appended with another one, and opkg does not collapse the empty
        # segment, so a server that does not either answers 404 with a URL
        # that names neither the doubled slash nor the real cause.
        r = run([sh, feed_path, "add", "http://feed.invalid/"], env, cwd=tmp)
        case("feed add registers exactly one slash after a trailing-slash base",
             r.returncode == 0
             and "src/gz 9router-go http://feed.invalid/x86_64" in open(feeds_conf).read(),
             "rc: %s, stderr: %r, conf: %r" % (r.returncode, r.stderr[-200:],
                                               open(feeds_conf).read()[:120]))
        # The scheme is matched case-insensitively because operators paste
        # URLs out of browsers; the https preflight fires for the uppercase
        # scheme too, and the line is registered as given.
        r = run([sh, feed_path, "add", "HTTPS://feed.invalid"], env, cwd=tmp)
        case("feed add accepts an uppercase scheme",
             r.returncode == 0 and "libustream" in r.stderr
             and "HTTPS://feed.invalid/x86_64" in open(feeds_conf).read(),
             "rc: %s, stderr: %r, conf: %r" % (r.returncode, r.stderr[-200:],
                                               open(feeds_conf).read()[:120]))
        r = run([sh, feed_path, "add", "https://feed.invalid"], env, cwd=tmp)
        case("feed add warns when the image has no https provider",
             "libustream" in r.stderr and os.path.exists(feeds_conf),
             "stderr: %r, conf: %r" % (r.stderr[-200:], os.path.exists(feeds_conf)))
        case("feed add registers this architecture's URL",
             "x86_64" in open(feeds_conf).read(),
             "conf: %r" % (open(feeds_conf).read()[:120],))
        # with the provider and a CA bundle present the same command is silent
        write(opkg_installed, "libustream-mbedtls\t2023-01-01\n", 0o644)
        write(ca_file, "ca\n", 0o644)
        run([sh, feed_path, "remove"], env, cwd=tmp)
        r = run([sh, feed_path, "add", "https://feed.invalid"], env, cwd=tmp)
        case("feed add is silent when https is available",
             "warning" not in r.stderr and "src/gz 9router-go https://" in open(feeds_conf).read(),
             "stderr: %r" % (r.stderr[-200:],))
        # 9a. detect_arch's FIRST branch reads /etc/openwrt_release, and that
        # path used to be host-dependent: absent on a Debian-family runner, so
        # the branch was dead code and every arch case above measured the opkg
        # stub instead. Retargeted into the temp dir the file becomes a fixture
        # of the case, so a case can name the architecture the way a real box
        # does — and the fallback still applies when the file is absent.
        if os.path.exists(feeds_conf):
            os.remove(feeds_conf)
        write(openwrt_release, "DISTRIB_ARCH='mvebu'\n", 0o644)
        r = run([sh, feed_path, "add", "http://feed.invalid"], env, cwd=tmp)
        conf = open(feeds_conf).read() if os.path.exists(feeds_conf) else ""
        case("DISTRIB_ARCH in the temp openwrt_release names the feed arch",
             r.returncode == 0 and "http://feed.invalid/mvebu" in conf
             and "x86_64" not in conf,
             "rc %s, conf %r" % (r.returncode, conf[:120]))
        # The base is scheme- and field-checked; the arch was the untouched
        # half of that guard. It lands in a `src/gz name url` line and opkg
        # parses that line by fields, so an arch carrying whitespace writes
        # a URL plus a stray field opkg reads as a truncated path, and one
        # carrying a newline injects a second stanza the next opkg update
        # fetches. The refuse names the arch, and nothing is written.
        if os.path.exists(feeds_conf):
            os.remove(feeds_conf)
        write(openwrt_release, "DISTRIB_ARCH='mvebu extra'\n", 0o644)
        r = run([sh, feed_path, "add", "http://feed.invalid"], env, cwd=tmp)
        case("feed add refuses an architecture outside the arch charset",
             r.returncode != 0 and "mvebu extra" in r.stderr
             and not os.path.exists(feeds_conf),
             "rc: %s, stderr: %r, conf: %r" % (r.returncode, r.stderr[-200:],
                                               os.path.exists(feeds_conf)))
        os.remove(openwrt_release)
        if os.path.exists(feeds_conf):
            os.remove(feeds_conf)
        r = run([sh, feed_path, "add", "http://feed.invalid"], env, cwd=tmp)
        conf = open(feeds_conf).read() if os.path.exists(feeds_conf) else ""
        case("an absent openwrt_release still falls back to opkg",
             "http://feed.invalid/x86_64" in conf,
             "conf %r" % (conf[:120],))
        # 9b. The fallback ends in `return 1`, and do_add answers "cannot
        # determine the OpenWrt architecture." The stub's answer was a
        # constant, so x86_64 always won: a box with no openwrt_release and
        # no real arch from opkg — the box that refusal was written for —
        # was a state the suite could not build. OPKG_ARCH_OUT names it now.
        if os.path.exists(feeds_conf):
            os.remove(feeds_conf)
        skip_env = dict(env)
        skip_env["OPKG_ARCH_OUT"] = "arch all 100\narch noarch 200\narch mvebu 7\n"
        r = run([sh, feed_path, "add", "http://feed.invalid"], skip_env, cwd=tmp)
        conf = open(feeds_conf).read() if os.path.exists(feeds_conf) else ""
        case("the opkg fallback skips the all and noarch entries",
             r.returncode == 0
             and "src/gz 9router-go http://feed.invalid/mvebu" in conf
             and "/all" not in conf and "/noarch" not in conf,
             "rc %s, conf %r" % (r.returncode, conf[:120]))
        if os.path.exists(feeds_conf):
            os.remove(feeds_conf)
        none_env = dict(env)
        none_env["OPKG_ARCH_OUT"] = ""
        r = run([sh, feed_path, "add", "http://feed.invalid"], none_env, cwd=tmp)
        case("no arch from either source refuses and writes nothing",
             r.returncode != 0
             and "cannot determine the OpenWrt architecture." in r.stderr
             and not os.path.exists(feeds_conf),
             "rc: %s, stderr: %r, conf: %r" % (r.returncode, r.stderr[-200:],
                                               os.path.exists(feeds_conf)))
        # The base-charset block below measures against the conf left here.
        run([sh, feed_path, "add", "http://feed.invalid"], env, cwd=tmp)
        # The base is written verbatim into a `src/gz name url` line, and
        # opkg parses that line by fields: a base carrying a space writes a
        # URL that ends at the space with the rest read as a comment, a base
        # carrying a newline writes a second injected src/gz line opkg then
        # fetches, and a backslash is one busybox echo escape from a mangled
        # URL. All four are refused before anything is written, so the
        # registered set of lines is byte-identical after each refusal.
        before = open(feeds_conf).read()
        for label, base in [
            ("a space", "http://host/pa th"),
            ("a newline", "http://host/feed\nsrc/gz evil http://evil.example"),
            ("a hash", "http://host/feed#fragment"),
            ("a backslash", "http://host/feed\\x"),
        ]:
            r = run([sh, feed_path, "add", base], env, cwd=tmp)
            case("feed add refuses a base with %s and writes nothing" % label,
                 r.returncode != 0 and open(feeds_conf).read() == before,
                 "rc: %s, stderr: %r, conf: %r" % (
                     r.returncode, r.stderr[-200:], open(feeds_conf).read()))
        # postinst checks three paths, the feed preflight only one: an image
        # carrying /etc/ssl/cert.pem (19.07+) or a bundle under /etc/pki was
        # told it was missing a ca-bundle. That is the warning operators learn
        # to ignore, so the same three paths are tested here.
        for stub, label in ((cert_pem, "cert.pem"),
                            (pki_ca, "/etc/pki/tls/certs/ca-bundle.crt")):
            for gone in (ca_file, cert_pem, pki_ca):
                if os.path.exists(gone):
                    os.remove(gone)
            write(stub, "ca\n", 0o644)
            r = run([sh, feed_path, "add", "https://feed.invalid"], env, cwd=tmp)
            case("feed add is silent when the CA bundle is %s" % label,
                 "ca-bundle" not in r.stderr and "libustream" not in r.stderr
                 and "src/gz 9router-go https://feed.invalid/x86_64" in open(feeds_conf).read(),
                 "stderr: %r, conf: %r" % (r.stderr[-200:], open(feeds_conf).read()[:120]))
        # grep exits 2 on a read error and on a bad pattern, not only on no
        # match, and `|| true` made both an empty tmp: an unreadable CONF
        # then replaced itself with an empty file, destroying every other
        # registered feed while the command answered 0 — the failure #310
        # fixed in postinst's conf_write, never carried to the second conf
        # file this package owns. Both sites must refuse the read error and
        # leave the file byte-identical.
        conf_bytes = "src/gz other http://other.example/x86_64\n"
        write(feeds_conf, conf_bytes, 0o644)
        os.chmod(feeds_conf, 0)
        for verb, cmd in (("add", ["add", "http://feed.invalid"]),
                          ("remove", ["remove"])):
            r = run([sh, feed_path] + cmd, env, cwd=tmp)
            os.chmod(feeds_conf, 0o644)
            case("feed %s refuses an unreadable conf and leaves it unchanged" % verb,
                 r.returncode != 0 and "cannot read" in r.stderr
                 and open(feeds_conf).read() == conf_bytes
                 and not os.path.exists(feeds_conf + ".tmp"),
                 "rc: %s, stderr: %r, conf: %r, tmp: %r" % (
                     r.returncode, r.stderr[-200:], open(feeds_conf).read(),
                     os.path.exists(feeds_conf + ".tmp")))
            os.chmod(feeds_conf, 0)
        # The conf is the operator's file, and an operator can carry it as a
        # symlink onto a shared feed list. add/remove built a $CONF.tmp and
        # mv'd it over the path: the link was replaced by a regular file, so
        # the target kept only its old lines, the new path lost every line
        # the target carried, and the mount the link pointed at stopped
        # receiving writes. The write is now a cat in place — the same
        # in-place pattern postinst's conf_write uses — so the link, the
        # mode and the inode survive.
        feed_target = os.path.join(tmp, "real-feeds.conf")
        write(feed_target, "src/gz other http://other.example/x86_64\n", 0o644)
        if os.path.exists(feeds_conf):
            os.remove(feeds_conf)
        os.symlink(feed_target, feeds_conf)
        run([sh, feed_path, "add", "http://feed.invalid"], env, cwd=tmp)
        case("feed add writes through a symlinked conf",
             os.path.islink(feeds_conf)
             and "src/gz other http://other.example/x86_64" in open(feed_target).read()
             and "src/gz 9router-go http://feed.invalid/x86_64" in open(feed_target).read(),
             "link: %r, target: %r" % (os.path.islink(feeds_conf),
                                       open(feed_target).read()[:120]))
        run([sh, feed_path, "remove"], env, cwd=tmp)
        case("feed remove writes through a symlinked conf",
             os.path.islink(feeds_conf)
             and "src/gz other http://other.example/x86_64" in open(feed_target).read()
             and "9router-go" not in open(feed_target).read(),
             "link: %r, target: %r" % (os.path.islink(feeds_conf),
                                       open(feed_target).read()[:120]))
        os.remove(feed_target)
        # 9b. FEED_BASE — the environment form do_add's first branch reads and
        # the helper's own header advertises. Every case above passes the URL
        # as an argument, so `base="${1:-$FEED_BASE}"` is driven by nothing:
        # an env-only registration could regress to a doubled slash, to an
        # unrefused schemeless URL, or to preferring the environment over the
        # argument the operator typed, with the whole suite green. The env is
        # a copy per case, so no case leaks its FEED_BASE into the next.
        if os.path.lexists(feeds_conf):
            os.remove(feeds_conf)
        feed_env = dict(env)
        feed_env["FEED_BASE"] = "http://mirror.invalid/"
        r = run([sh, feed_path, "add"], feed_env, cwd=tmp)
        case("FEED_BASE with a trailing slash registers one slash",
             r.returncode == 0
             and "src/gz 9router-go http://mirror.invalid/x86_64" in (text_of(feeds_conf) or ""),
             "rc: %s, stderr: %r, conf: %r" % (r.returncode, r.stderr[-200:],
                                               (text_of(feeds_conf) or "")[:120]))
        run([sh, feed_path, "remove"], feed_env, cwd=tmp)
        # The scheme guard is the same one the argument form gets, and it has
        # to run for the env value too: opkg parses a schemeless src/gz URL
        # as a fetch error that names neither the bad line nor the expected
        # form, and nothing else stands between the env and that write. The
        # refusal leaves the conf byte-identical — remove has already emptied
        # it of the feed line, so "unchanged" is the assertion, not "absent".
        before = text_of(feeds_conf) or ""
        feed_env["FEED_BASE"] = "mirror.invalid/9router"
        r = run([sh, feed_path, "add"], feed_env, cwd=tmp)
        # The named base is the assertion, not "http://": the no-URL refusal
        # also prints an http:// example, so that substring cannot tell the
        # scheme refusal (which names the bad value) from the missing-URL one
        # (which never looks at FEED_BASE at all).
        case("FEED_BASE with no scheme is refused and writes nothing",
             r.returncode != 0 and "mirror.invalid/9router" in r.stderr
             and (text_of(feeds_conf) or "") == before,
             "rc: %s, stderr: %r, conf: %r" % (r.returncode, r.stderr[-200:],
                                               text_of(feeds_conf)))
        # The argument is the operator's own word; the environment is the
        # default. `${1:-$FEED_BASE}` keeps that order, and `status`'s output
        # is the proof: an env value that won would silently redirect a feed
        # the operator named on the command line.
        feed_env["FEED_BASE"] = "http://mirror.invalid/"
        r = run([sh, feed_path, "add", "http://override.invalid"], feed_env, cwd=tmp)
        conf = text_of(feeds_conf) or ""
        case("an argument overrides FEED_BASE",
             r.returncode == 0
             and "src/gz 9router-go http://override.invalid/x86_64" in conf
             and "mirror" not in conf,
             "rc: %s, stderr: %r, conf: %r" % (r.returncode, r.stderr[-200:],
                                               conf[:120]))
        # 10. postinst and prerm — the two scripts only the VM suite reached.
        #
        # The install-time runtime copy, the version gate that decides when to
        # replace it, and the /etc/sysupgrade.conf append are the package's
        # riskiest lines, and none of them is visible without a router: the
        # failure is a silently stale binary or a wiped database after a
        # firmware flash, so until now only the ~25-minute VM/kiri suites
        # proved them. These cases drive the packaged text of both scripts with
        # every absolute path retargeted into the temp dir, the way the init
        # body above is driven.
        #
        # `@VERSION@` stays unreplaced: tools/ipkbuild substitutes the release
        # at build time, so the harness compares against the placeholder the
        # packaged text carries, which is the only value available here.
        pkg_state = os.path.join(tmp, "etc-9router-go")
        pkg_sysupgrade = os.path.join(tmp, "sysupgrade.conf")
        pkg_default = os.path.join(tmp, "opt", "9router")
        pkg_bin = os.path.join(tmp, "usr-libexec-9router-go")
        pkg_calls = os.path.join(tmp, "initd-pkg-calls.log")
        # The stub both scripts reach through `/etc/init.d/9router-go`: it
        # records the call and answers 0 for stop/start/enable/disable, and
        # dispatches sync_cron and warn_cron_absent into the real init body
        # above. The cron entries are owned by that script, and the
        # no-cron warning is its own once-per-boot check, so implementing
        # either here would test a second copy of logic nobody ships.
        initd_pkg = os.path.join(tmp, "initd-pkg")
        initd_pkg_real = os.path.join(tmp, "initd-pkg-real.sh")
        write(initd_pkg_real, prelude + _injected("20130", 1) + retarget(body)
              + '\ninitscript="$1"\naction="$2"\nshift 2\n"$action" "$@"\n')
        write(initd_pkg,
              "#!/bin/sh\n"
              'printf "%s\\n" "$*" >> "' + sh_path(pkg_calls) + '"\n'
              'case "$1" in\n'
              '  sync_cron|warn_cron_absent)\n'
              '    exec "' + sh_path(sh) + '" "' + sh_path(initd_pkg_real)
              + '" 9router-go "$@" ;;\n'
              "esac\n"
              "exit 0\n")

        # The luci-app package's postinst clears two LuCI caches and reloads
        # rpcd, so the same paths have to be presentable either way. The cache
        # globs and the dispatcher/menu paths are retargeted; /etc/init.d/rpcd
        # falls out of retarget()'s own /etc/init.d/cron-style rewrite only if
        # it is named, so it is named here.
        luci_indexcache = os.path.join(tmp, "luci-indexcache")
        luci_modules = os.path.join(tmp, "luci-modulecache")
        luci_dispatcher = os.path.join(tmp, "dispatcher.lua")
        luci_menu = os.path.join(tmp, "menu.d")
        rpcd_initd = os.path.join(tmp, "initd-rpcd")
        rpcd_calls = os.path.join(tmp, "rpcd.calls")
        os.makedirs(luci_modules, exist_ok=True)
        os.makedirs(luci_menu, exist_ok=True)
        write(rpcd_initd, "#!/bin/sh\nprintf '%s\\n' \"$*\" >> \""
              + sh_path(rpcd_calls) + "\"\nexit 0\n", 0o755)

        def retarget_luci_pkg(text):
            text = retarget(text)
            text = text.replace("/tmp/luci-indexcache", sh_path(luci_indexcache))
            text = text.replace("/tmp/luci-modulecache", sh_path(luci_modules))
            text = text.replace("/usr/lib/lua/luci/dispatcher.lua",
                                sh_path(luci_dispatcher))
            text = text.replace("/usr/share/luci/menu.d", sh_path(luci_menu))
            text = text.replace("/etc/init.d/rpcd", sh_path(rpcd_initd))
            return text

        def retarget_pkg(text):
            text = retarget(text)
            text = text.replace("/usr/libexec/9router-go/9router-go", sh_path(pkg_bin))
            text = text.replace("/etc/9router-go", sh_path(pkg_state))
            text = text.replace("/etc/sysupgrade.conf", sh_path(pkg_sysupgrade))
            text = text.replace("DEFAULT_DATA_DIR=/opt/9router",
                                "DEFAULT_DATA_DIR=" + sh_path(pkg_default))
            # postinst and prerm talk to the init script; the init cases above
            # keep the plain recording stub.
            text = text.replace(sh_path(initd_stub), sh_path(initd_pkg))
            return text

        postinst_text = retarget_pkg(open(os.path.join(src, "postinst")).read())
        prerm_text = retarget_pkg(open(os.path.join(src, "prerm")).read())
        # A runnable stub, not a text payload: postinst's replace gate probes
        # the installed copy with `version`, so the copy this file becomes has
        # to answer 0 for the up-to-date case to be provable at all.
        pkg_bin_stub = "#!/bin/sh\n# stands in for the gateway binary in the shell harness\nexit 0\n"
        write(pkg_bin, pkg_bin_stub, 0o755)

        def fresh_pkg(name):
            """A clean data dir, state dir and sysupgrade.conf for one case."""
            d = os.path.join(tmp, name)
            shutil.rmtree(d, ignore_errors=True)
            os.makedirs(d, exist_ok=True)
            shutil.rmtree(pkg_state, ignore_errors=True)
            os.makedirs(pkg_state, exist_ok=True)
            write(pkg_sysupgrade, "# files sysupgrade must keep\n", 0o644)
            open(pkg_calls, "w").close()
            return d

        def pkg_rows(d, extra=()):
            # The stub resolves `9router-go.main.<opt>` through a section named
            # `main`, which is the shape it can store (see resolve() in
            # UCI_STUB).
            return ["main.data_dir=" + sh_path(d),
                    "main.port=20130",
                    "main.healthcheck=1"] + list(extra)

        def run_pkg(text, args, d, extra=(), instroot=None):
            write(db, "".join("%s\n" % r for r in pkg_rows(d, extra)), 0o644)
            path = os.path.join(tmp, "pkg-step.sh")
            write(path, text)
            e = dict(env)
            if instroot:
                e["IPKG_INSTROOT"] = instroot
            return run([sh, path] + list(args), e, cwd=tmp)

        def runtime_of(d):
            return os.path.join(d, "bin", "9router-go")

        version_file = os.path.join(pkg_state, "runtime-version")
        crontab = os.path.join(crontab_dir, "root")

        # 8b. postinst's install banner prints the port the service will
        # actually bind. The banner read the option raw while start_service
        # clamps the same option to 20130 outside 1-65535, so
        # `option port 99999` printed http://<router-lan-ip>:99999 while the
        # gateway bound 20130: the operator's first click failed on a value
        # the package itself had rejected. The clamp is the init script's
        # (the case guard settles the spelling, the length test short-
        # circuits before `[` sees a number it cannot parse, the range test
        # settles 1-65535). The port row is written as the config's only
        # port, so the stub cannot answer the default for the rejected
        # spellings and pass for the wrong reason.
        def banner_port(value, name):
            d = fresh_pkg(name)
            write(db, "main.data_dir=%s\nmain.port=%s\nmain.healthcheck=1\n"
                  % (sh_path(d), value), 0o644)
            path = os.path.join(tmp, name + ".sh")
            write(path, postinst_text)
            return run([sh, path], env, cwd=tmp)

        for value, want in (("99999", "20130"),
                            ("0", "20130"),
                            ("not-a-port", "20130"),
                            ("99999999999999999999", "20130"),
                            ("20131", "20131")):
            r = banner_port(value, "pkg-banner")
            out = r.stdout or ""
            banner = [l for l in out.splitlines() if "Dashboard" in l]
            case("the install banner prints port %s as %s" % (value, want),
                 r.returncode == 0
                 and banner == ["  Dashboard : http://<router-lan-ip>:%s" % want],
                 "exit %d, banner: %r, stderr %r" % (
                     r.returncode, banner, r.stderr[-200:]))
        r = banner_port("99999999999999999999", "pkg-banner-oversized")
        case("an oversized port in the banner leaves stderr clean",
             r.stderr.strip() == "", "stderr: %r" % (r.stderr[-200:],))

        # 1-3. the runtime copy and its version gate.
        d = fresh_pkg("pkg-data-copy")
        r = run_pkg(postinst_text, [], d)
        case("first postinst installs the runtime copy",
             os.path.isfile(runtime_of(d)) and os.access(runtime_of(d), os.X_OK)
             and text_of(runtime_of(d)) == pkg_bin_stub,
             "exit %d, runtime exists=%r payload=%r" % (
                 r.returncode, os.path.isfile(runtime_of(d)),
                 text_of(runtime_of(d))))
        recorded = text_of(version_file)
        case("first postinst records the runtime version",
             recorded is not None and recorded.strip() == "@VERSION@",
             "recorded: %r" % (recorded,))
        # The two environment secrets postinst fills once, the same way it
        # fills jwt_secret: the gateway reads both with hardcoded fallbacks,
        # so every install that never generated them runs the published
        # default — an API key and a machine id that are the ones printed in
        # the repository. The "once" half is the point: a second install
        # minting a different pair would rotate both on every upgrade.
        d = fresh_pkg("pkg-data-secrets")
        run_pkg(postinst_text, [], d)
        first = sections(db).get("main", {})
        case("first postinst generates api_key_secret",
             len(first.get("api_key_secret", "")) >= 16,
             "api_key_secret: %r" % (first.get("api_key_secret"),))
        case("first postinst generates machine_id_salt",
             len(first.get("machine_id_salt", "")) >= 16,
             "machine_id_salt: %r" % (first.get("machine_id_salt"),))
        run_pkg(postinst_text, [], d,
                extra=["main.api_key_secret=" + first.get("api_key_secret", ""),
                       "main.machine_id_salt=" + first.get("machine_id_salt", "")])
        second = sections(db).get("main", {})
        case("a second postinst keeps the generated secrets",
             second.get("api_key_secret") == first.get("api_key_secret")
             and second.get("machine_id_salt") == first.get("machine_id_salt"),
             "first: %r, second: %r" % (first.get("api_key_secret"),
                                        second.get("api_key_secret")))
        # A self-update rewrites the runtime copy in place (`9router-go
        # update`), so a postinst that cannot tell an up-to-date copy from a
        # stale one would restore the package binary over it: silent flash wear
        # on every upgrade, and a downgraded binary after a self-update.
        with open(runtime_of(d), "a") as fh:
            fh.write("self-updated build\n")
        stamp = os.stat(runtime_of(d)).st_mtime_ns
        run_pkg(postinst_text, [], d)
        case("a second postinst with the same version does not rewrite the copy",
             "self-updated build\n" in open(runtime_of(d)).read()
             and os.stat(runtime_of(d)).st_mtime_ns == stamp,
             "mtime %d -> %d" % (stamp, os.stat(runtime_of(d)).st_mtime_ns))
        write(version_file, "1.0.0-recorded\n", 0o644)
        r = run_pkg(postinst_text, [], d)
        case("a differing recorded version replaces the runtime copy",
             text_of(runtime_of(d)) == pkg_bin_stub
             and (text_of(version_file) or "").strip() == "@VERSION@",
             "exit %d, runtime: %r" % (r.returncode, text_of(runtime_of(d))))

        # 4. a custom data_dir has to be named to sysupgrade, once.
        d = fresh_pkg("pkg-data-sysupgrade")
        run_pkg(postinst_text, [], d)
        keep_db, keep_uploads = sh_path(d) + "/db", sh_path(d) + "/uploads"
        lines = (text_of(pkg_sysupgrade) or "").splitlines()
        case("a non-default data_dir is appended to sysupgrade.conf",
             lines.count(keep_db) == 1 and lines.count(keep_uploads) == 1
             and "# files sysupgrade must keep" in lines,
             "lines: %r" % (lines,))
        # 4b. with no /etc/sysupgrade.conf there is nothing to append to, and
        # the shipped keep.d comment promises a warning there: silence would
        # mean the operator learns the wipe on the next "keep settings" flash.
        os.remove(pkg_sysupgrade)
        r = run_pkg(postinst_text, [], d)
        out = r.stdout or ""
        case("a missing sysupgrade.conf warns and invents nothing",
             (not os.path.exists(pkg_sysupgrade)) and (
                 "9router-go: warning: no /" in out) and (
                 "sysupgrade.conf, so " in out) and (
                 " is not in any" in out) and (
                 (d + "/db") in out),
             "wrote a file: %s, warned: %s, gives the fix: %s" % (
                 os.path.exists(pkg_sysupgrade),
                 "9router-go: warning" in out,
                 ">> /etc/sysupgrade.conf" in out))

        # 4d. the append assumes /etc/sysupgrade.conf ends with a newline: an
        # operator-edited file that does not leaves the last line and the first
        # appended path concatenated, so sysupgrade never recognizes the db
        # path and the next "keep settings" flash discards the database — and
        # no later install repairs it, because the db line is present. The
        # fixture is the shape an editor leaves behind, not a malformed file.
        d = fresh_pkg("pkg-data-sysupgrade-nl")
        write(pkg_sysupgrade,
              "# files sysupgrade must keep\n%s/db-no-newline" % sh_path(d),
              0o644)
        run_pkg(postinst_text, [], d)
        lines = (text_of(pkg_sysupgrade) or "").splitlines()
        case("a sysupgrade.conf with no final newline gains both keep lines",
             lines == ["# files sysupgrade must keep",
                       sh_path(d) + "/db-no-newline",
                       sh_path(d) + "/db",
                       sh_path(d) + "/uploads"],
             "lines: %r" % (lines,))

        # 4e. the append was gated on the db path alone, so a conf that already held
        # half the pair never gained the other half: the flash kept the database
        # and lost every uploaded logo, and no later install repaired it because
        # the db line was still present. Each path is appended on its own, and
        # the fixture is the file with only the db entry.
        d = fresh_pkg("pkg-data-sysupgrade-half")
        write(pkg_sysupgrade,
              "# files sysupgrade must keep\n%s/db\n" % sh_path(d), 0o644)
        run_pkg(postinst_text, [], d)
        lines = (text_of(pkg_sysupgrade) or "").splitlines()
        case("a half-present keep pair gains the missing uploads line",
             lines.count(sh_path(d) + "/db") == 1
             and lines.count(sh_path(d) + "/uploads") == 1,
             "lines: %r" % (lines,))
        # And a second install over the complete pair appends neither half again.
        run_pkg(postinst_text, [], d)
        lines = (text_of(pkg_sysupgrade) or "").splitlines()
        case("a complete keep pair is not appended twice",
             lines.count(sh_path(d) + "/db") == 1
             and lines.count(sh_path(d) + "/uploads") == 1,
             "lines: %r" % (lines,))

        # 4c. when the data_dir moves, the keep entries move with it and the old
        # pair leaves. Before this, postinst only ever appended: a data_dir that
        # moved from one mount to another, or back to the default, left the old
        # pair in /etc/sysupgrade.conf forever. The live pair either never got
        # appended at all or sat beside a path that holds nothing, and the
        # operator's keep list stopped describing the box.
        record = os.path.join(pkg_state, "sysupgrade-data-dir")

        def run_rows(rows):
            write(db, "".join("%s\n" % r for r in rows), 0o644)
            path = os.path.join(tmp, "pkg-step.sh")
            write(path, postinst_text)
            return run([sh, path], env, cwd=tmp)

        # Case 4 left the record pointing at d and (4b) removed the conf, so
        # both are rebuilt as an install that followed the operator to a second
        # mount would find them.
        write(pkg_sysupgrade,
              "# files sysupgrade must keep\n%s/db\n%s/uploads\n"
              % (sh_path(d), sh_path(d)), 0o644)
        write(record, "%s\n" % sh_path(d), 0o644)
        d2 = os.path.join(tmp, "data-second-mount")
        os.makedirs(d2, exist_ok=True)
        run_rows(["main.data_dir=" + sh_path(d2), "main.port=20130",
                  "main.healthcheck=1"])
        lines = (text_of(pkg_sysupgrade) or "").splitlines()
        case("a moved data_dir replaces the old keep entries",
             lines.count(sh_path(d) + "/db") == 0
             and lines.count(sh_path(d2) + "/db") == 1
             and lines.count(sh_path(d2) + "/uploads") == 1
             and "# files sysupgrade must keep" in lines,
             "lines: %r, record: %r" % (lines, text_of(record)))
        # The record is what makes removal exact: a hand-written line in the
        # same file survives, and the pair we added does not.
        with open(pkg_sysupgrade, "a") as fh:
            fh.write("%s/db\n" % sh_path(d))
        run_rows(["main.port=20130", "main.healthcheck=1"])
        lines = (text_of(pkg_sysupgrade) or "").splitlines()
        case("the default data_dir leaves no stale keep entry",
             lines.count(sh_path(d2) + "/db") == 0
             and lines.count(sh_path(d) + "/db") == 1
             and not os.path.exists(record),
             "lines: %r, record: %r" % (lines, text_of(record)))

        # 4f. the removal built `grep -v -e "^$old_dir/db$"` from the operator's
        # own path, and a dot in a data_dir is a regex any-character: a recorded
        # /mnt/a.b matched the hand-written /mnt/axb/db keep line too, so a
        # data_dir that moved deleted another directory's keep entry. The write
        # path already matched literally (grep -qxF); the removal now does the
        # same, and the fixture is the dot-dir beside its one-character sibling.
        d = fresh_pkg("pkg-data.dot")
        sibling = sh_path(d).replace(".dot", "xdot")
        write(pkg_sysupgrade,
              "# files sysupgrade must keep\n%s/db\n%s/uploads\n%s/db\n"
              % (sh_path(d), sh_path(d), sibling), 0o644)
        write(record, "%s\n" % sh_path(d), 0o644)
        d2 = os.path.join(tmp, "data-dot-moved")
        os.makedirs(d2, exist_ok=True)
        run_rows(["main.data_dir=" + sh_path(d2), "main.port=20130",
                  "main.healthcheck=1"])
        lines = (text_of(pkg_sysupgrade) or "").splitlines()
        case("a dot in the old data_dir spares the sibling keep line",
             lines.count(sh_path(d) + "/db") == 0
             and lines.count(sh_path(d) + "/uploads") == 0
             and lines.count(sibling + "/db") == 1
             and lines.count(sh_path(d2) + "/db") == 1
             and lines.count(sh_path(d2) + "/uploads") == 1,
             "lines: %r" % (lines,))

        # 4h. the database can be moved off flash with db_path, and the keep
        # set has to follow the file. The gateway resolves the database
        # through DATABASE_URL and then DB_PATH, so an operator with a USB
        # mount names the file there. Before this the pair was derived from
        # data_dir alone, so /etc/sysupgrade.conf archived the default db
        # directory — a path nothing wrote — while the live database sat
        # outside every keep set and a "keep settings" flash discarded it.
        d = fresh_pkg("pkg-data-db-path")
        db_file = os.path.join(tmp, "mnt-sda1", "9router", "data.sqlite")
        run_rows(["main.data_dir=" + sh_path(pkg_default), "main.port=20130",
                  "main.healthcheck=1",
                  "main.db_path=" + sh_path(db_file)])
        lines = (text_of(pkg_sysupgrade) or "").splitlines()
        case("a db_path keep entry names the directory holding the database",
             lines.count(sh_path(os.path.dirname(db_file))) == 1
             and lines.count(sh_path(pkg_default) + "/uploads") == 0
             and lines.count(sh_path(pkg_default) + "/db") == 0,
             "lines: %r, record: %r" % (lines, text_of(record)))
        case("the record holds the data_dir and the db_path it came from",
             text_of(record) == "%s\n%s\n" % (sh_path(pkg_default),
                                             sh_path(db_file)),
             "record: %r" % (text_of(record),))
        case("a db_path keeps the uploads line out of a duplicated keep set",
             lines.count("# files sysupgrade must keep") == 1,
             "lines: %r" % (lines,))
        # The db_path that moved replaces the pair it replaces: a record
        # holding a db_path is derived from what it names, so the old
        # directory leaves and the new one arrives.
        db_file2 = os.path.join(tmp, "mnt-sda1", "other", "data.sqlite")
        run_rows(["main.data_dir=" + sh_path(pkg_default), "main.port=20130",
                  "main.healthcheck=1",
                  "main.db_path=" + sh_path(db_file2)])
        lines = (text_of(pkg_sysupgrade) or "").splitlines()
        case("a moved db_path replaces the keep directory it left",
             lines.count(sh_path(os.path.dirname(db_file))) == 0
             and lines.count(sh_path(os.path.dirname(db_file2))) == 1,
             "lines: %r" % (lines,))
        # Clearing the option puts the database back under data_dir: the keep.d
        # drop-in covers that directory, so the entry and the record both go.
        run_rows(["main.data_dir=" + sh_path(pkg_default), "main.port=20130",
                  "main.healthcheck=1"])
        lines = (text_of(pkg_sysupgrade) or "").splitlines()
        case("a cleared db_path leaves the database to the keep.d drop-in",
             lines.count(sh_path(os.path.dirname(db_file2))) == 0
             and not os.path.exists(record),
             "lines: %r, record: %r" % (lines, text_of(record)))

        # 4g. a trailing slash is not part of the path: '/opt/9router/' used to
        # read as a custom directory, so postinst appended '/opt/9router//db'
        # beside the keep.d drop-in, recorded a non-default value, and the next
        # install with a plain '/opt/9router' found the two dirs different and
        # churned another pair. Two installs carrying the slash must land on the
        # plain pair once, and the default with a slash must stay the default.
        d = fresh_pkg("pkg-data-slash")
        for _ in range(2):
            run_rows(["main.data_dir=" + sh_path(d) + "/", "main.port=20130",
                      "main.healthcheck=1"])
        lines = (text_of(pkg_sysupgrade) or "").splitlines()
        case("a trailing slash in data_dir writes the plain keep paths once",
             lines.count(sh_path(d) + "/db") == 1
             and lines.count(sh_path(d) + "/uploads") == 1
             and not any("//" in l for l in lines),
             "lines: %r" % (lines,))
        fresh_pkg("pkg-data-default-slash")
        run_rows(["main.data_dir=" + sh_path(pkg_default) + "/",
                  "main.port=20130", "main.healthcheck=1"])
        lines = (text_of(pkg_sysupgrade) or "").splitlines()
        case("a trailing slash on the default data_dir stays the default",
             lines == ["# files sysupgrade must keep"]
             and not os.path.exists(record),
             "lines: %r, record: %r" % (lines, text_of(record)))

        # 8c. the secret generator's floor: sha256sum and md5sum are the only
        # generators postinst may reach for. base64 sat between them and the
        # return-1 arm as a third branch, but base64 is not an 18.06 default
        # applet (AGENTS.md's userspace floor), so a build that lacks both
        # hashers lacks it too — the branch could only run where it pretended
        # a generator exists. A PATH with neither hasher must name every
        # ungenerated secret and still complete the install, committing
        # nothing: the gateway reads an absent option as "generate one per
        # start", so a later install can still fill the options in. The
        # tree-wide ratchet the deletion buys: base64 stays callable only by
        # the guarded router-master-key use — the key's required shape IS the
        # base64 of 32 bytes, which no other 18.06 applet produces.
        gen_bindir = os.path.join(tmp, "bin-nogen")
        os.makedirs(gen_bindir, exist_ok=True)
        for tool in ("sed", "grep", "cat", "cp", "mv", "rm", "mkdir", "dd",
                     "tr", "tail", "base64"):
            host_tool = shutil.which(tool)
            if host_tool:
                os.symlink(host_tool, os.path.join(gen_bindir, tool))
        nogen_env = dict(env)
        nogen_env["PATH"] = gen_bindir
        nogen_env["LOGGER_FILE"] = os.path.join(tmp, "nogen-logger.log")
        d = fresh_pkg("pkg-data-nogen")
        write(db, "".join("%s\n" % r for r in pkg_rows(d)), 0o644)
        path = os.path.join(tmp, "pkg-nogen.sh")
        write(path, postinst_text)
        r = run([sh, path], nogen_env, cwd=tmp)
        gen_log = text_of(nogen_env["LOGGER_FILE"]) or ""
        case("a PATH with neither hasher names the ungenerated secrets",
             r.returncode == 0
             and "could not generate a JWT secret; the gateway will use a per-start one" in gen_log
             and "could not generate api_key_secret; the gateway will use its default" in gen_log
             and "could not generate machine_id_salt; the gateway will use its default" in gen_log
             and "installed @VERSION@" in gen_log
             and "9router-go @VERSION@ installed." in (r.stdout or ""),
             "exit %d, log: %r, stderr: %r" % (
                 r.returncode, gen_log[-400:], r.stderr[-200:]))
        case("a PATH with neither hasher commits no secret",
             sections(db).get("main", {}).get("jwt_secret", "") == ""
             and sections(db).get("main", {}).get("api_key_secret", "") == ""
             and sections(db).get("main", {}).get("machine_id_salt", "") == "",
             "jwt: %r, api_key: %r, salt: %r" % (
                 sections(db).get("main", {}).get("jwt_secret"),
                 sections(db).get("main", {}).get("api_key_secret"),
                 sections(db).get("main", {}).get("machine_id_salt")))
        calls = []
        for name in sorted(os.listdir(src)):
            p = os.path.join(src, name)
            if not os.path.isfile(p):
                continue
            for i, line in enumerate(open(p).read().splitlines(), 1):
                s = line.strip()
                if s.startswith("#"):
                    continue
                if re.search(r"(?:^|[|;&]|\$\()\s*base64\b", line):
                    calls.append("%s:%d %s" % (name, i, s))
        case("no shipped script calls base64 outside the master-key use",
             len(calls) == 1 and calls[0].startswith("postinst:")
             and "router_master_key=$(dd" in calls[0],
             "calls: %r" % (calls,))

        # 5. `opkg upgrade` keeps the old service running until the new one
        # starts; prerm must not stop it, and must not start removing things
        # postinst is about to rewrite.
        d = fresh_pkg("pkg-data-prerm")
        run_pkg(postinst_text, [], d)
        installed_calls = text_of(pkg_calls)
        r = run_pkg(prerm_text, ["upgrade"], d)
        case("prerm upgrade exits 0 without touching anything",
             r.returncode == 0 and text_of(pkg_calls) == installed_calls,
             "exit %d, init calls: %r" % (r.returncode, text_of(pkg_calls)))
        case("prerm upgrade leaves the runtime copy and the cron entry in place",
             os.path.isfile(runtime_of(d))
             and "9router-go-healthcheck" in (text_of(crontab) or "")
             and "operator-job" in (text_of(crontab) or ""),
             "runtime=%r, cron=%r" % (os.path.isfile(runtime_of(d)), text_of(crontab)))

        # 5b. postinst must restart the service, not start it. On the upgrade
        # path prerm exits 0 without stopping the old process, and procd's
        # `start` skips an instance that is already running — so a `start`
        # here leaves the pre-upgrade binary serving until the next reboot,
        # which is the opposite of what 9router-go.init's own service_triggers
        # comment promises. `restart` runs stop before start, so the binary
        # the upgrade installed takes effect on that upgrade.
        d = fresh_pkg("pkg-data-restart")
        run_pkg(postinst_text, [], d)
        pkg_init_calls = (text_of(pkg_calls) or "").splitlines()
        case("postinst restarts the service instead of starting it",
             "restart" in pkg_init_calls and "start" not in pkg_init_calls,
             "init calls: %r" % (pkg_init_calls,))

        # 5b2. an image with no cron package installs both cron entries and
        # runs neither. start_service warns about that once per boot, but it
        # runs under procd, so the warning lands in logd — an `opkg install`
        # prints the banner and says nothing about cron, while postinst's
        # own stdout is where the CA-bundle warning already goes. The
        # install path names the same loss through the init script's
        # warning path, which owns the check and the once-per-boot marker.
        cron_state(False)
        for path in (marker,):
            if os.path.exists(path):
                os.remove(path)
        d = fresh_pkg("pkg-cron-absent")
        r = run_pkg(postinst_text, [], d)
        out = r.stdout or ""
        case("postinst warns that the health check and backups will never run",
             "no cron is running" in out and "health check" in out
             and "scheduled backups" in out and "opkg install cron" in out,
             "out: %r" % (out,))
        # The paired case: a healthy cron keeps the install quiet. The
        # warning names a loss, and one printed on every box is one an
        # operator learns to ignore.
        cron_state(True)
        for path in (marker,):
            if os.path.exists(path):
                os.remove(path)
        r = run_pkg(postinst_text, [], fresh_pkg("pkg-cron-present"))
        case("postinst stays quiet about cron when cron runs",
             "no cron is running" not in (r.stdout or ""),
             "out: %r" % (r.stdout,))
        for path in (marker,):
            if os.path.exists(path):
                os.remove(path)

        # 5c. the luci-app package's own control script. It ships three
        # behaviours no suite drove: clearing both LuCI caches so the menu
        # entry appears without a reboot, the rpcd reload, and the JS-only
        # LuCI hint naming luci-compat. A regression in any of the three
        # ships as "the page does not show up" with no failing suite anywhere.
        luci_text = retarget_luci_pkg(
            open(os.path.join(src, "luci-app-9router-go/postinst")).read())
        luci_path = os.path.join(tmp, "luci-postinst.sh")
        write(luci_path, luci_text)

        def luci_state(dispatcher, menu, executable_rpcd=True):
            if dispatcher:
                write(luci_dispatcher, "-- dispatcher stub\n", 0o644)
            elif os.path.exists(luci_dispatcher):
                os.remove(luci_dispatcher)
            menu_json = os.path.join(luci_menu, "luci-base.json")
            if menu:
                write(menu_json, "{}\n", 0o644)
            elif os.path.exists(menu_json):
                os.remove(menu_json)
            open(rpcd_calls, "w").close()
            if executable_rpcd:
                write(rpcd_initd, "#!/bin/sh\nprintf '%s\\n' \"$*\" >> \""
                      + sh_path(rpcd_calls) + "\"\nexit 0\n", 0o755)
            else:
                write(rpcd_initd, "not an init script\n", 0o644)

        # (a) 18.06 shape: no dispatcher and no menu data - the script clears
        # what does not exist and says nothing, which is the whole contract on
        # the oldest release this package supports.
        luci_state(False, False, executable_rpcd=False)
        r = run([sh, luci_path], env, cwd=tmp)
        out = r.stdout or ""
        case("luci postinst on 18.06 clears nothing and says nothing",
             r.returncode == 0 and "luci-compat" not in out
             and "reload" not in out, "out: %r" % (out,))
        case("luci postinst is silent when rpcd is absent or not executable",
             open(rpcd_calls).read() == "", "rpcd calls: %r" % (open(rpcd_calls).read(),))

        # (b) 19.07+ shape: both caches cleared, rpcd reloaded, dispatcher
        # present so no hint.
        write(luci_indexcache, "cached menu\n", 0o644)
        write(os.path.join(luci_modules, "controller.lua"), "-- cached\n", 0o644)
        luci_state(True, False)
        r = run([sh, luci_path], env, cwd=tmp)
        out = r.stdout or ""
        case("luci postinst clears both caches",
             not os.path.exists(luci_indexcache)
             and not any(os.scandir(luci_modules)), "indexcache=%r modules=%r" % (
                 os.path.exists(luci_indexcache), os.path.exists(luci_modules)))
        case("luci postinst reloads rpcd",
             "reload" in open(rpcd_calls).read(),
             "rpcd calls: %r" % (open(rpcd_calls).read(),))
        case("luci postinst stays silent when the Lua dispatcher exists",
             "luci-compat" not in out, "out: %r" % (out,))

        # (c) 21.02+ shape: no dispatcher, but menu data proves LuCI is
        # installed, so the hint names the package that fixes it.
        luci_state(False, True)
        r = run([sh, luci_path], env, cwd=tmp)
        out = r.stdout or ""
        case("luci postinst names luci-compat on a JS-only LuCI",
             "luci-compat" in out and "opkg install luci-compat" in out
             and "dashboard is on its own port" in out, "out: %r" % (out,))
        luci_state(False, False)
        r = run([sh, luci_path], env, cwd=tmp)
        e = dict(env)
        e["IPKG_INSTROOT"] = "/tmp/staging"
        write(luci_indexcache, "staged cache\n", 0o644)
        r2 = run([sh, luci_path], e, cwd=tmp)
        case("luci postinst exits early under IPKG_INSTROOT",
             r2.returncode == 0 and os.path.exists(luci_indexcache),
             "cache removed: %r" % (not os.path.exists(luci_indexcache),))

        # The removal side of the same mechanism. LuCI 19.07+ caches menu and
        # controller discovery under /tmp, so removing the app without a postrm
        # leaves its entry in the menu until a reboot, and opening it errors
        # against a controller that is gone. Same two paths, same two lines.
        luci_postrm_text = retarget_luci_pkg(
            open(os.path.join(src, "luci-app-9router-go/postrm")).read())
        luci_postrm_path = os.path.join(tmp, "luci-postrm.sh")
        write(luci_postrm_path, luci_postrm_text)
        luci_state(False, False)
        write(luci_indexcache, "cached menu\n", 0o644)
        write(os.path.join(luci_modules, "controller.lua"), "-- cached\n", 0o644)
        rm = run([sh, luci_postrm_path], env, cwd=tmp)
        case("luci postrm clears both caches",
             rm.returncode == 0
             and not os.path.exists(luci_indexcache)
             and not any(os.scandir(luci_modules)),
             "indexcache=%r modules=%r" % (
                 os.path.exists(luci_indexcache), os.path.exists(luci_modules)))
        e2 = dict(env)
        e2["IPKG_INSTROOT"] = "/tmp/staging"
        write(luci_indexcache, "staged cache\n", 0o644)
        rm2 = run([sh, luci_postrm_path], e2, cwd=tmp)
        case("luci postrm exits early under IPKG_INSTROOT",
             rm2.returncode == 0 and os.path.exists(luci_indexcache),
             "cache removed: %r" % (not os.path.exists(luci_indexcache),))

        # 5d. the LuCI form's write/validate guard. The scripts above are the
        # packaged helpers; the LuCI page is the other runtime surface an
        # operator touches, and its trusted_proxies guard once shipped an
        # IPv4-only matcher that dropped fd00::/8, ::1, a bare address and a
        # list with a space after the comma — no write and no error, so the
        # entry never reached UCI while the page looked accepted. The CBI
        # tree is the only place that behaviour lives, so the shipped
        # main.lua is loaded against the stub Map/Value and driven through
        # the spellings the docs promise, asserting what each one stores and
        # that a wrong entry surfaces an error instead of silence. The stub
        # also models the UCI option itself, because a guard that returns on
        # an empty submission reads exactly like one that deleted it: what
        # the next Save reads back is the difference between clearing the
        # trusted ranges and leaving the old one trusted behind an empty
        # field.
        lua = shutil.which("lua5.1") or shutil.which("lua") \
            or shutil.which("luajit")
        cbi_main = os.path.join(
            src, "luci-app-9router-go/luasrc/model/cbi/9router-go/main.lua")
        if not lua:
            print("SKIP: no Lua interpreter on PATH (luci CBI guard cases)")
        elif not os.path.exists(cbi_main):
            print("SKIP: no packaged CBI tree at %s" % cbi_main)
        else:
            stub = os.path.join(tmp, "luci-cbi-stub.lua")
            write(stub, LUCI_STUB, 0o644)

            def cbi_round(field, submitted=None, dual=False, uci=None):
                argv = [field]
                if dual:
                    argv.append("--dual")
                if submitted is not None:
                    argv.append(submitted)
                call_env = dict(env)
                if uci is not None:
                    call_env["LUCI_STUB_UCI"] = uci
                r = run([lua, stub, cbi_main] + argv, call_env, cwd=tmp)
                if r.returncode != 0:
                    return {"PARSE": "exit %d: %r" % (
                        r.returncode, (r.stderr or "")[-200:])}
                fields = {}
                for line in (r.stdout or "").splitlines():
                    if "|" in line:
                        k, _, v = line.partition("|")
                        fields[k] = v
                return fields

            # (spelling, what the form must store; None = refuse loudly)
            for spelling, expected in [
                ("192.168.1.0/24", "192.168.1.0/24"),
                ("10.0.0.0/8, 192.168.1.0/24", "10.0.0.0/8,192.168.1.0/24"),
                ("fd00::/8", "fd00::/8"),
                ("2001:db8::/32", "2001:db8::/32"),
                ("::1", "::1"),
                ("192.168.1.5", "192.168.1.5"),
                ("fd00::1", "fd00::1"),
                # RFC 4291's alternative form: the low 32 bits written as a
                # dotted quad, which netip.ParsePrefix accepts. The gateway's
                # ParseCIDRList (internal/auth/session.go) parses this list
                # with netip, so what the page refuses the runtime reads.
                ("2001:db8::192.168.1.1/64", "2001:db8::192.168.1.1/64"),
                ("2001:db8::192.168.1.1", "2001:db8::192.168.1.1"),
                ("::ffff:192.168.1.1/128", "::ffff:192.168.1.1/128"),
                # The quad stands for the address's final two 16-bit groups,
                # so the uncompressed spelling takes six hex groups before it.
                ("2001:db8:1:2:3:4:192.168.1.1/64", "2001:db8:1:2:3:4:192.168.1.1/64"),
                ("192.168.1.0/33", None),
                ("2001:db8::/129", None),
                ("fe80::1%eth0", None),
                ("a:b:c:", None),
                # netip refuses an octet or a prefix length written with a
                # leading zero ("192.168.001.1", "192.168.1.0/024" - Go's
                # ParseAddr/ParsePrefix reject both), and the gateway reads
                # this list with netip. Storing one leaves the page showing a
                # saved list whose entry the runtime never parses, so the
                # refusal belongs here, beside the /33 and /129 cases.
                ("192.168.001.1", None),
                ("192.168.001.0/24", None),
                ("192.168.1.0/024", None),
                ("fd00::/08", None),
                ("2001:db8::192.168.001.1/64", None),
                # The unspecified address and its catch-all CIDR. netip reads
                # both ("::" as the bare address, "::/0" as the prefix), and
                # the IPv4 counterparts of each already pass this guard below;
                # refusing the IPv6 spelling is the same defect the dotted-quad
                # case above was: a form the runtime reads is an error on the
                # page, so an operator cannot store "trust every peer" for
                # IPv6 while the identical 0.0.0.0/0 goes through.
                ("0.0.0.0", "0.0.0.0"),
                ("0.0.0.0/0", "0.0.0.0/0"),
                ("::", "::"),
                ("::/0", "::/0"),
                # A dotted quad that is not the trailing 32 bits, or an octet
                # outside 0-255, is not an address in either spelling.
                ("1.2.3.4::", None),
                ("2001:db8::999.1.1.1/64", None),
                ("not-an-ip", None),
            ]:
                f = cbi_round("trusted_proxies", spelling)
                label = "luci trusted_proxies %r" % (spelling,)
                if f.get("PARSE"):
                    case(label, False, "the CBI tree does not parse: %s"
                         % f["PARSE"])
                elif expected is None:
                    case(label, f.get("STORED") == "-" and
                         f.get("ERROR") != "-",
                         "stored=%r error=%r" % (f.get("STORED"),
                                                 f.get("ERROR")))
                else:
                    case(label, f.get("STORED") == expected and
                         f.get("ERROR") == "-" and f.get("UCI") == expected,
                         "stored=%r error=%r uci=%r" % (f.get("STORED"),
                                                        f.get("ERROR"),
                                                        f.get("UCI")))

            # A refused submission must not disturb what is stored: a typo
            # beside a good list cannot drop the good entry silently.
            f = cbi_round("trusted_proxies", "192.168.1.0/33",
                          uci="10.0.0.0/8")
            case("luci trusted_proxies keeps the stored list when the "
                 "submission is refused",
                 f.get("STORED") == "-" and f.get("ERROR") != "-"
                 and f.get("UCI") == "10.0.0.0/8",
                 "stored=%r error=%r uci=%r" % (f.get("STORED"),
                                                f.get("ERROR"),
                                                f.get("UCI")))

            f = cbi_round("trusted_proxies", "fd00::/8", uci="10.0.0.0/8")
            case("luci trusted_proxies replaces the stored list",
                 f.get("UCI") == "fd00::/8",
                 "stored=%r uci=%r" % (f.get("STORED"), f.get("UCI")))

            # The operator-facing half of the contract: clearing the field
            # and saving must remove the stored option, not leave the old
            # range trusted behind an empty field.
            for label, kw in [
                ("an empty submission", {}),
                ("write with no value", {"dual": True}),
            ]:
                f = cbi_round("trusted_proxies", "", uci="10.0.0.0/8", **kw)
                case("luci trusted_proxies %s clears the stored option"
                     % label,
                     f.get("STORED") == "-" and f.get("ERROR") == "-"
                     and f.get("UCI") == "-" and not f.get("PARSE"),
                     "stored=%r error=%r uci=%r parse=%r" % (
                         f.get("STORED"), f.get("ERROR"), f.get("UCI"),
                         f.get("PARSE")))

            f = cbi_round("trusted_proxies", "10.0.0.0/8, fd00::/8", dual=True)
            case("luci trusted_proxies write with no value stores the "
                 "normalized list",
                 f.get("STORED") == "10.0.0.0/8,fd00::/8"
                 and f.get("UCI") == "10.0.0.0/8,fd00::/8",
                 "stored=%r parse=%r" % (f.get("STORED"), f.get("PARSE")))

            # The session secret is the opposite of every field above: an
            # empty submission must leave what is stored. A password field
            # submits empty unless it is typed into, and the base write
            # stores what it is handed — so without the write guard every
            # Save on the page blanks the secret postinst generated from
            # /dev/urandom, signs out every dashboard session, and the
            # gateway mints a new one on the next start. The comment in
            # main_test.go claims this guard is pinned; the harness had no
            # jwt_secret case at all, so deleting the whole guard left both
            # suites green.
            f = cbi_round("jwt_secret", "", uci="installed-secret")
            case("luci jwt_secret an empty submission keeps the stored secret",
                 f.get("STORED") == "-" and f.get("ERROR") == "-"
                 and f.get("UCI") == "installed-secret"
                 and not f.get("PARSE"),
                 "stored=%r error=%r uci=%r parse=%r" % (
                     f.get("STORED"), f.get("ERROR"), f.get("UCI"),
                     f.get("PARSE")))
            # Typing a value still replaces it — the rotation path the field
            # exists for, so the guard is the empty submission only.
            f = cbi_round("jwt_secret", "rotated-secret",
                          uci="installed-secret")
            case("luci jwt_secret a typed value replaces the stored secret",
                 f.get("STORED") == "rotated-secret"
                 and f.get("UCI") == "rotated-secret"
                 and not f.get("PARSE"),
                 "stored=%r uci=%r parse=%r" % (
                     f.get("STORED"), f.get("UCI"), f.get("PARSE")))

            # backup_time carries the same dual-arity guard, and an empty
            # submission there has to delete the option too: the runtime
            # falls back to 03:30 for an absent one (9router-go.init:
            # config_get hhmm main backup_time '03:30'), so the page has to
            # be able to reach that state.
            f = cbi_round("backup_time", "04:15", uci="03:30")
            case("luci backup_time stores a valid HH:MM",
                 f.get("STORED") == "04:15" and f.get("UCI") == "04:15",
                 "stored=%r uci=%r parse=%r" % (f.get("STORED"),
                                                f.get("UCI"),
                                                f.get("PARSE")))
            f = cbi_round("backup_time", "24:00", uci="04:15")
            case("luci backup_time refuses a value outside HH:MM",
                 f.get("STORED") == "-" and f.get("ERROR") != "-"
                 and f.get("UCI") == "04:15" and not f.get("PARSE"),
                 "stored=%r error=%r uci=%r parse=%r" % (
                     f.get("STORED"), f.get("ERROR"), f.get("UCI"),
                     f.get("PARSE")))
            for label, kw in [
                ("an empty submission", {}),
                ("write with no value", {"dual": True}),
            ]:
                f = cbi_round("backup_time", "", uci="04:15", **kw)
                case("luci backup_time %s clears the stored option" % label,
                     f.get("STORED") == "-" and f.get("UCI") == "-"
                     and not f.get("PARSE"),
                     "stored=%r uci=%r parse=%r" % (
                         f.get("STORED"), f.get("UCI"), f.get("PARSE")))

            # The listen address carries the same dual-arity guard, and the
            # rule is the service's own. 9router-go.init exports HOST for an
            # IPv4 address, a hostname or an IPv6 literal - RFC 4291's
            # dotted-quad spelling of an address's low 32 bits included, which
            # the listener binds to the IPv4 address itself - and falls back
            # to every interface for every other spelling; the probe reads the
            # same option with the same rule. The page's platform `host`
            # datatype is a generic validator this package does not own and
            # cannot tune, so the field carries the runtime's rule the way
            # trusted_proxies and backup_time do: what the page accepts is
            # what the service exports. Without the guard the page stores the
            # spellings the service refuses - a host:port pair, a MAC's six
            # hex groups, a truncated address - and keeps showing one while
            # the bind silently fell back to every interface.
            for spelling, expected in [
                ("::", "::"),
                ("::1", "::1"),
                ("2001:db8::1", "2001:db8::1"),
                ("2001:db8:0:0:0:0:0:1", "2001:db8:0:0:0:0:0:1"),
                ("1::", "1::"),
                ("192.168.1.10", "192.168.1.10"),
                ("127.0.0.1", "127.0.0.1"),
                ("gateway.lan", "gateway.lan"),
                # RFC 4291's alternative form: the low 32 bits written as a
                # dotted quad, which netip parses and the listener binds.
                ("::ffff:192.168.1.1", "::ffff:192.168.1.1"),
                ("::FFFF:192.168.1.1", "::FFFF:192.168.1.1"),
                ("2001:db8::192.168.1.1", "2001:db8::192.168.1.1"),
                ("1:2:3:4:5:6:192.168.1.1", "1:2:3:4:5:6:192.168.1.1"),
                ("::192.168.1.1", "::192.168.1.1"),
                ("64:ff9b::10.0.0.1", "64:ff9b::10.0.0.1"),
                # the spellings the service refuses, the same list the init
                # and probe cases above are pinned against
                ("localhost:20130", None),
                ("abcd:20130", None),
                ("aa:bb:cc:dd:ee:ff", None),
                ("fe80:12:34", None),
                (":::", None),
                ("12345:1:2", None),
                ("http://192.168.1.10", None),
                ("not a host", None),
                ("/opt/9router", None),
                ("::ffff:192.168.001.1", None),
                ("::ffff:999.1.1.1", None),
                ("1:2:3:4:5:6:7:192.168.1.1", None),
                ("fe80::192.168.1.1%eth0", None),
                ("::ffff:192.168.1.1.5", None),
                ("192.168.1.1.5:80", None),
                # the colon-free half of the same divergence: the runtime
                # reads a digits-and-dots value as an address only when it is
                # a canonical dotted quad, so these spellings are refused by
                # netip and the lookup fails on start — the page must not
                # store an address the bind never uses.
                ("192.168.001.1", None),
                ("192.168.01.1", None),
                ("192.168.1.999", None),
                ("1.2.3.4.5", None),
                ("192.168.1.1.5", None),
                ("192.168.1.", None),
                (".192.168.1", None),
                # the same reject-list gap the service carried: the page's
                # charset refused a space, a tab, '/' and '=', so a value
                # whose only sin is a character outside the hostname/address
                # set was stored — and the service then dropped it, the page
                # showing an address the bind never used. What the page
                # accepts is what the service exports.
                ("192.168.1.1;reboot", None),
                ("user@192.168.1.1", None),
                ("192.168.1.1,10.0.0.1", None),
                ("192.168.1.1#x", None),
                ("host*", None),
                ("a'b", None),
                ("192.168.1.1~", None),
                ("{a}", None),
            ]:
                f = cbi_round("host", spelling)
                label = "luci host %r" % (spelling,)
                if f.get("PARSE"):
                    case(label, False, "the CBI tree does not parse: %s"
                         % f["PARSE"])
                elif expected is None:
                    case(label, f.get("STORED") == "-" and
                         f.get("ERROR") != "-",
                         "stored=%r error=%r" % (f.get("STORED"),
                                                 f.get("ERROR")))
                else:
                    case(label, f.get("STORED") == expected and
                         f.get("ERROR") == "-" and f.get("UCI") == expected,
                         "stored=%r error=%r uci=%r" % (f.get("STORED"),
                                                        f.get("ERROR"),
                                                        f.get("UCI")))
            # A refused submission must not disturb what is stored: a typo
            # beside a good address cannot drop it silently.
            f = cbi_round("host", "aa:bb:cc:dd:ee:ff", uci="192.168.1.10")
            case("luci host keeps the stored address when the submission is refused",
                 f.get("STORED") == "-" and f.get("ERROR") != "-"
                 and f.get("UCI") == "192.168.1.10",
                 "stored=%r error=%r uci=%r" % (f.get("STORED"),
                                                f.get("ERROR"), f.get("UCI")))
            # An underscore hostname is a legal DNS label the runtime
            # resolves, but the charset test refuses every byte outside the
            # address/hostname set — the same refusal the service makes, on
            # the same value. The page's inline error has to name that
            # refusal for what it is, so the operator can tell a refused
            # legal hostname (which the service drops for a bind on every
            # interface, the opposite of the LAN-restricted bind that was
            # configured) from a value no parser would read at all.
            f = cbi_round("host", "my_router", uci="192.168.1.10")
            case("luci host names a charset refusal distinctly",
                 f.get("STORED") == "-"
                 and "charset" in (f.get("ERROR") or "")
                 and f.get("UCI") == "192.168.1.10" and not f.get("PARSE"),
                 "stored=%r error=%r uci=%r parse=%r" % (
                     f.get("STORED"), f.get("ERROR"), f.get("UCI"),
                     f.get("PARSE")))
            # Clearing the field and saving deletes the option: the service
            # reads an absent host as its own default (every interface), so
            # the page has to be able to reach that state.
            for label, kw in [
                ("an empty submission", {}),
                ("write with no value", {"dual": True}),
            ]:
                f = cbi_round("host", "", uci="192.168.1.10", **kw)
                case("luci host %s clears the stored option" % label,
                     f.get("STORED") == "-" and f.get("ERROR") == "-"
                     and f.get("UCI") == "-" and not f.get("PARSE"),
                     "stored=%r error=%r uci=%r parse=%r" % (
                         f.get("STORED"), f.get("ERROR"), f.get("UCI"),
                         f.get("PARSE")))
            f = cbi_round("host", "2001:db8::1", dual=True)
            case("luci host write with no value stores the submitted address",
                 f.get("STORED") == "2001:db8::1"
                 and f.get("UCI") == "2001:db8::1",
                 "stored=%r parse=%r" % (f.get("STORED"), f.get("PARSE")))

            # data_dir is the one option every consumer resolves verbatim,
            # with the empty string as the runtime's own spelling for the
            # default: the init script's `case` maps it to /opt/9router, and
            # so do postinst, prerm, the backup helper and the launcher. The
            # field accepted anything, so a relative path stored, postinst's
            # `mkdir -p` ran it relative to '/', the keep-set pair named a
            # path sysupgrade cannot use, and the page showed a directory
            # that means nothing. The page must refuse what the runtime
            # cannot use, the way the host field beside it does.
            for spelling, expected in [
                ("/opt/9router", "/opt/9router"),
                ("/mnt/sda1/9router", "/mnt/sda1/9router"),
                ("/mnt/usb/9router-data", "/mnt/usb/9router-data"),
                # the runtime resolves these relative to '/': the service
                # mkdirs /db, postinst mkdirs /bin, and the keep set names a
                # path sysupgrade cannot reach
                ("opt/9router", None),
                ("data", None),
                ("./data", None),
                # a leading or trailing space is a different directory to
                # every reader, and mkdir -p creates both spellings
                (" /opt/9router", None),
                ("/opt/9router ", None),
                ("/opt/9 router", None),
                ("/opt/9router\tdb", None),
                # the shell's own spelling, which no reader expands
                ("~/9router", None),
            ]:
                f = cbi_round("data_dir", spelling)
                label = "luci data_dir %r" % (spelling,)
                if f.get("PARSE"):
                    case(label, False, "the CBI tree does not parse: %s"
                         % f["PARSE"])
                elif expected is None:
                    case(label, f.get("STORED") == "-" and
                         f.get("ERROR") != "-",
                         "stored=%r error=%r" % (f.get("STORED"),
                                                 f.get("ERROR")))
                else:
                    case(label, f.get("STORED") == expected and
                         f.get("ERROR") == "-" and f.get("UCI") == expected,
                         "stored=%r error=%r uci=%r" % (f.get("STORED"),
                                                        f.get("ERROR"), f.get("UCI")))

            # A refused submission must not disturb what is stored: a typo
            # beside a good directory cannot drop it silently, or the next
            # Save moves the gateway back to the default.
            f = cbi_round("data_dir", "data", uci="/mnt/sda1/9router")
            case("luci data_dir keeps the stored directory when the "
                 "submission is refused",
                 f.get("STORED") == "-" and f.get("ERROR") != "-"
                 and f.get("UCI") == "/mnt/sda1/9router",
                 "stored=%r error=%r uci=%r" % (f.get("STORED"), f.get("ERROR"),
                                                f.get("UCI")))

            # The empty submission is the runtime's spelling for the default,
            # so the field has to be able to reach that state.
            for label, kw in [
                ("an empty submission", {}),
                ("write with no value", {"dual": True}),
            ]:
                f = cbi_round("data_dir", "", uci="/mnt/sda1/9router", **kw)
                case("luci data_dir %s clears the stored option" % label,
                     f.get("STORED") == "-" and f.get("ERROR") == "-"
                     and f.get("UCI") == "-" and not f.get("PARSE"),
                     "stored=%r error=%r uci=%r parse=%r" % (
                         f.get("STORED"), f.get("ERROR"), f.get("UCI"),
                         f.get("PARSE")))
            # db_path is the same rule one consumer deeper: the init exports
            # the stored path verbatim as DB_PATH, the gateway resolves it
            # against its procd cwd (/) and postinst's keep_dirs follows only
            # a /*/* spelling, so a relative value is stored, exported,
            # resolved against / and left out of the keep set - the page
            # shows a saved path nothing uses. The data_dir field above
            # refuses the same spelling with the same shape; the empty
            # submission still clears the option, which every reader maps
            # to the packaged layout.
            for spelling, expected in [
                ("/mnt/sda1/9router/data.sqlite", "/mnt/sda1/9router/data.sqlite"),
                ("/opt/9router/db/data.sqlite", "/opt/9router/db/data.sqlite"),
                # the gateway resolves these relative to '/': the database
                # lands at /data.sqlite, and keep_dirs' /*/* matcher leaves
                # the keep pair at the default, so a settings flash
                # discards the moved database
                ("data.sqlite", None),
                ("opt/9router/data.sqlite", None),
                ("./data.sqlite", None),
                # a leading or trailing space is a different file to every
                # reader, and the gateway creates the directory it names
                (" /mnt/sda1/data.sqlite", None),
                ("/mnt/sda1/data.sqlite ", None),
                ("/mnt/sda1/data .sqlite", None),
                ("/mnt/sda1/data\tsqlite", None),
                # the shell's own spelling, which no reader expands
                ("~/data.sqlite", None),
            ]:
                f = cbi_round("db_path", spelling)
                label = "luci db_path %r" % (spelling,)
                if f.get("PARSE"):
                    case(label, False, "the CBI tree does not parse: %s"
                         % f["PARSE"])
                elif expected is None:
                    case(label, f.get("STORED") == "-" and
                         f.get("ERROR") != "-",
                         "stored=%r error=%r" % (f.get("STORED"),
                                                 f.get("ERROR")))
                else:
                    case(label, f.get("STORED") == expected and
                         f.get("ERROR") == "-" and f.get("UCI") == expected,
                         "stored=%r error=%r uci=%r" % (f.get("STORED"),
                                                        f.get("ERROR"),
                                                        f.get("UCI")))

            # A refused submission must not disturb what is stored: a typo
            # beside a good path cannot drop it silently, or the next Save
            # moves the database back to the default.
            f = cbi_round("db_path", "data.sqlite",
                          uci="/mnt/sda1/9router/data.sqlite")
            case("luci db_path keeps the stored path when the submission is "
                 "refused",
                 f.get("STORED") == "-" and f.get("ERROR") != "-"
                 and f.get("UCI") == "/mnt/sda1/9router/data.sqlite",
                 "stored=%r error=%r uci=%r" % (f.get("STORED"),
                                                f.get("ERROR"),
                                                f.get("UCI")))

            # The empty submission is the runtime's spelling for the
            # default, so the field has to be able to reach that state.
            for label, kw in [
                ("an empty submission", {}),
                ("write with no value", {"dual": True}),
            ]:
                f = cbi_round("db_path", "",
                              uci="/mnt/sda1/9router/data.sqlite", **kw)
                case("luci db_path %s clears the stored option" % label,
                     f.get("STORED") == "-" and f.get("ERROR") == "-"
                     and f.get("UCI") == "-" and not f.get("PARSE"),
                     "stored=%r error=%r uci=%r parse=%r" % (
                         f.get("STORED"), f.get("ERROR"), f.get("UCI"),
                         f.get("PARSE")))
            # 5h. the overview template's dashboard link has to name the
            # address the gateway is bound to, not the one the browser
            # happened to reach LuCI on: with host='127.0.0.1' (the
            # documented LAN-off setting) the old link pointed a LAN browser
            # at a port bound to loopback, and an IPv6 bind was emitted
            # unbracketed ("http://2001:db8::1:20130/"), an address no
            # browser resolves. The shipped template is executed, not
            # reimplemented: its own preamble runs against a stub LuCI
            # environment and prints the address the link is built from, so
            # what the case asserts is the shipped text.
            overview = os.path.join(
                src, "luci-app-9router-go/luasrc/view/9router-go/overview.htm")
            overview_text = open(overview).read()
            case("the overview template reads the host option",
                 'uci:get("9router-go", "main", "host")' in overview_text,
                 "the template never reads 9router-go.main.host")
            # The anchor is gated, not just re-aimed: the loopback bind is
            # the case where no link can be followed from a LAN browser, and
            # the pin below is what stops the gate from being dropped again.
            case("the overview template gates the dashboard link on the bind",
                 "<% if show_link then %>" in overview_text
                 and "pcdata(hostname)" in overview_text
                 and "<%= hostname %>" not in overview_text,
                 "the anchor is unconditional, or renders hostname unescaped")
            # The preamble is the text between the file's first `<%` and
            # its `%>`, with the leading `<%#...-%>` comment block dropped
            # first: it is a plain run of Lua statements, so a stub that
            # provides the modules it requires is all a render needs.
            chunk = overview_text.split("-%>", 1)[1].split("%>", 1)[0]
            chunk = chunk.split("<%", 1)[1]
            # The preamble's own terminator is `-%>`, so the split on `%>`
            # leaves its trailing hyphen behind: a bare `-` is not Lua.
            chunk = chunk.strip()
            if chunk.endswith("-"):
                chunk = chunk[:-1]
            view_preamble = os.path.join(tmp, "overview-preamble.lua")
            # The probe is appended to the chunk rather than printed after
            # it: dofile's chunk cannot see a `local` of another chunk, and
            # the address the template decides is a local. One statement,
            # and everything above it is the shipped text.
            write(view_preamble,
                  chunk + '\nio.write(hostname or "")\nio.write("\\n")\n')
            view_stub = os.path.join(tmp, "luci-view-stub.lua")
            write(view_stub, LUCI_VIEW_STUB, 0o644)

            def view_dash(port, host, server_name):
                # The pid file and the version record do not exist here, so
                # the template's liveness probe and version badge both stay
                # silent and the address decision is all that is exercised.
                e = dict(env)
                e["LUCI_OPT_PORT"] = port
                e["LUCI_OPT_HOST"] = host
                e["SERVER_NAME"] = server_name
                e.pop("HTTP_HOST", None)
                r = run([lua, view_stub, view_preamble], e, cwd=tmp)
                return (r.stdout or "").strip(), r

            # (host option, SERVER_NAME, port option, the link's host part)
            for host, server_name, port, want in (
                # every interface: the address LuCI was reached on is one
                # the gateway listens on too, so it stays
                ("", "192.168.1.1", "20130", "192.168.1.1"),
                ("::", "192.168.1.1", "20130", "192.168.1.1"),
                ("0.0.0.0", "192.168.1.1", "20130", "192.168.1.1"),
                ("", "router.lan:8080", "20130", "router.lan"),
                # a loopback bind is deliberately off the LAN: no browser on
                # another address can follow the link, so there is none
                ("127.0.0.1", "192.168.1.1", "20130", ""),
                ("::1", "192.168.1.1", "20130", ""),
                # an IPv6 literal needs its brackets: the unbracketed
                # spelling is one address a browser cannot parse
                ("2001:db8::1", "192.168.1.1", "20130", "[2001:db8::1]"),
                ("::ffff:192.168.1.1", "192.168.1.1", "20130",
                 "[::ffff:192.168.1.1]"),
                # a bind an operator chose: the link is that address
                ("192.168.1.10", "192.168.1.1", "20130", "192.168.1.10"),
                ("gateway.lan", "192.168.1.1", "20131", "gateway.lan"),
                # the port the option names, not the packaged default
                ("", "192.168.1.1", "20131", "192.168.1.1"),
            ):
                got, r = view_dash(port, host, server_name)
                case("the dashboard link for host %r follows the bind (%s)"
                     % (host or "none", port), got == want,
                     "link host: %r, rc %d, stderr %r" % (
                         got, r.returncode, (r.stderr or "")[-200:]))
                case("the dashboard link for host %r leaves stderr clean"
                     % (host or "none",), r.returncode == 0
                     and r.stderr.strip() == "",
                     "rc %d, stderr %r" % (r.returncode,
                                           (r.stderr or "")[-200:]))

            # The numeric fields carry only datatype uinteger, which starts
            # at 0 and stops nowhere, while every reader clamps: the init
            # script drops an interval above five digits back to 0, clamps
            # both limits at 1048576, backup rewrites a seven-digit count
            # to 7 (and a zero to 1), and the health check floors the
            # threshold and the timeout at 1. The page showed a saved number
            # the runtime never used. numeric_cap is the reader's own
            # bound, so each field refuses a value it would clamp away and
            # still stores the largest one the reader accepts.
            for field, cap in [
                ("auto_update_interval_hours", 99999),
                ("backup_keep", 9999999),
                ("mem_limit", 1048576),
                ("nofile_limit", 1048576),
                ("healthcheck_threshold", 9999),
                ("healthcheck_timeout", 99999),
                ("max_json_body_mb", 1024),
                ("healthcheck_backoff", 999999),
            ]:
                f = cbi_round(field, "99999999")
                case("luci %s refuses a value its reader clamps away" % field,
                     f.get("STORED") == "-" and f.get("ERROR") != "-"
                     and not f.get("PARSE"),
                     "stored=%r error=%r parse=%r" % (
                         f.get("STORED"), f.get("ERROR"), f.get("PARSE")))
                f = cbi_round(field, str(cap))
                case("luci %s stores the largest value its reader accepts"
                     % field,
                     f.get("STORED") == str(cap) and f.get("ERROR") == "-"
                     and f.get("UCI") == str(cap),
                     "stored=%r error=%r uci=%r parse=%r" % (
                         f.get("STORED"), f.get("ERROR"), f.get("UCI"),
                         f.get("PARSE")))
            # The floor half: the threshold and the timeout restart on the
            # first failed probe (or hang the probe) at 0, and backup_keep's
            # rotation rewrites a zero to 1.
            for field in ("healthcheck_threshold", "healthcheck_timeout",
                          "backup_keep"):
                f = cbi_round(field, "0")
                case("luci %s refuses 0, which its reader floors away" % field,
                     f.get("STORED") == "-" and f.get("ERROR") != "-"
                     and not f.get("PARSE"),
                     "stored=%r error=%r parse=%r" % (
                         f.get("STORED"), f.get("ERROR"), f.get("PARSE")))
            # And the fields where the runtime documents 0: the interval's
            # "the gateway's own interval" and both limits' "disabled" /
            # "system default".
            for field in ("auto_update_interval_hours", "mem_limit",
                          "nofile_limit", "healthcheck_backoff"):
                f = cbi_round(field, "0")
                case("luci %s stores 0, the value its reader documents"
                     % field,
                     f.get("STORED") == "0" and f.get("ERROR") == "-"
                     and not f.get("PARSE"),
                     "stored=%r error=%r parse=%r" % (
                         f.get("STORED"), f.get("ERROR"), f.get("PARSE")))
            # max_json_body_mb is the same shape but its own bound: the gateway
            # reads 1..1024, and 0 is the packaged default the export passes
            # through to the gateway's own 10 MiB ceiling. The two values the
            # issue names are the ones the export refuses — 2000 and a number
            # too long for the export's own magnitude test — so the page has to
            # refuse both instead of storing a setting the service drops.
            for spelling in ("2000", "99999999999999999999", "10 MiB", "1025"):
                f = cbi_round("max_json_body_mb", spelling)
                case("luci max_json_body_mb refuses %r, which the export "
                     "drops" % spelling,
                     f.get("STORED") == "-" and f.get("ERROR") != "-"
                     and not f.get("PARSE"),
                     "stored=%r error=%r parse=%r" % (
                         f.get("STORED"), f.get("ERROR"), f.get("PARSE")))
            for spelling in ("1024", "1", "0"):
                f = cbi_round("max_json_body_mb", spelling)
                case("luci max_json_body_mb stores %r" % spelling,
                     f.get("STORED") == spelling and f.get("ERROR") == "-"
                     and f.get("UCI") == spelling and not f.get("PARSE"),
                     "stored=%r error=%r uci=%r parse=%r" % (
                         f.get("STORED"), f.get("ERROR"), f.get("UCI"),
                         f.get("PARSE")))

            # base_url carries no datatype bound at all, and its comment
            # claims the origin rule is enforced on the page while the init
            # script is the only place that applies it. The rule is the
            # service's own: http:// or https:// followed by a host of
            # letters, digits, '.', '-' and ':' and nothing else — a path, a
            # trailing slash, whitespace or any other scheme is refused at
            # the export with one logd line, so the page must refuse it here
            # rather than show a saved origin the gateway never reads.
            for spelling, expected in [
                ("http://192.168.1.1:20130", "http://192.168.1.1:20130"),
                ("https://gateway.lan", "https://gateway.lan"),
                ("http://10.0.0.1", "http://10.0.0.1"),
                ("https://gateway.lan:8443", "https://gateway.lan:8443"),
                ("http://2001:db8::1", "http://2001:db8::1"),
                # the spellings the init script refuses and the export drops
                ("http://192.168.1.1:20130/dashboard", None),
                ("http://192.168.1.1/", None),
                ("ftp://192.168.1.1", None),
                ("192.168.1.1:20130", None),
                ("http://", None),
                ("http://192.168.1.1 x", None),
                ("http://user@192.168.1.1", None),
                ("http://192.168.1.1:20130/", None),
            ]:
                f = cbi_round("base_url", spelling)
                label = "luci base_url %r" % (spelling,)
                if f.get("PARSE"):
                    case(label, False, "the CBI tree does not parse: %s"
                         % f["PARSE"])
                elif expected is None:
                    case(label, f.get("STORED") == "-" and
                         f.get("ERROR") != "-",
                         "stored=%r error=%r" % (f.get("STORED"),
                                                 f.get("ERROR")))
                else:
                    case(label, f.get("STORED") == expected and
                         f.get("ERROR") == "-" and f.get("UCI") == expected,
                         "stored=%r error=%r uci=%r" % (f.get("STORED"),
                                                        f.get("ERROR"),
                                                        f.get("UCI")))
            # A refused submission must not disturb what is stored: a pasted
            # path beside a working origin cannot drop it silently.
            f = cbi_round("base_url", "http://192.168.1.1:20130/dashboard",
                          uci="http://192.168.1.1:20130")
            case("luci base_url keeps the stored origin when the submission "
                 "is refused",
                 f.get("STORED") == "-" and f.get("ERROR") != "-"
                 and f.get("UCI") == "http://192.168.1.1:20130",
                 "stored=%r error=%r uci=%r" % (f.get("STORED"),
                                                f.get("ERROR"),
                                                f.get("UCI")))

            # 5g. the LuCI controller's backup action must read the helper's
            # output through a pipe, not a shell redirect onto a predictable
            # /tmp path: rpcd runs this action as root, so a local user who
            # pre-creates a symlink at /tmp/9router-go-backup.out has root
            # truncate and write the link's target. The captured output never
            # needed a file. The shipped controller text runs unretargeted
            # here — rewriting the predictable path would hide exactly what
            # the case proves — so the symlink is planted at the real path
            # and the sentinel behind it must survive the action untouched.
            # The action endpoint's answer is captured too, which is what
            # separates "the sentinel survived" from "the action never ran".
            backup_out = "/tmp/9router-go-backup.out"
            backup_sentinel = os.path.join(tmp, "backup-sentinel")
            write(backup_sentinel, "sentinel contents\n", 0o644)
            backup_aside = os.path.join(tmp, "backup-out-aside")
            had_backup_out = os.path.lexists(backup_out)
            if had_backup_out:
                os.rename(backup_out, backup_aside)
            os.symlink(backup_sentinel, backup_out)
            controller_stub = os.path.join(tmp, "luci-controller-stub.lua")
            write(controller_stub, LUCI_CONTROLLER_STUB, 0o644)
            controller_pkg = os.path.join(
                src, "luci-app-9router-go/luasrc/controller/9router-go.lua")
            controller_env = dict(env)
            controller_env["LUCI_ACTION"] = "backup"
            r = run([lua, controller_stub, controller_pkg], controller_env,
                    cwd=tmp)
            try:
                sentinel_after = text_of(backup_sentinel)
                case("a symlinked backup output file leaves the sentinel "
                     "unchanged",
                     sentinel_after == "sentinel contents\n",
                     "sentinel now %r, answer %r, stderr %r" % (
                         sentinel_after, (r.stdout or "")[-200:],
                         (r.stderr or "")[-200:]))
                case("the backup action answered the request it was given",
                     '"action":"backup"' in (r.stdout or ""),
                     "answer: %r" % ((r.stdout or "")[-300:],))
            finally:
                os.remove(backup_out)
                if had_backup_out:
                    os.rename(backup_aside, backup_out)

        # 5e. the LuCI controller's service endpoint. Lifecycle actions go
        # through /etc/init.d/9router-go, and the branch ran the script and
        # threw its status away, then wrote ok:true unconditionally: a stop
        # that failed, a start procd refused or a verb rc.common rejects on
        # this release all reported success to the page, which paints the
        # badge green. run_backup checked rc for the one action that needed
        # it. The stub below drives service_action with os.execute answering
        # what the init script answers, so the page's ok: is decided by the
        # same value a failed init script produces.
        ctrl_lua = os.path.join(
            src, "luci-app-9router-go/luasrc/controller/9router-go.lua")
        if not lua:
            print("SKIP: no Lua interpreter on PATH (luci controller cases)")
        elif not os.path.exists(ctrl_lua):
            print("SKIP: no packaged controller at %s" % ctrl_lua)
        else:
            ctrl_stub = os.path.join(tmp, "luci-ctrl-stub.lua")
            write(ctrl_stub, LUCI_CTRL_STUB, 0o644)

            def ctrl_round(action, rc, helper_out=None, pid=None,
                           extra_env=None):
                # The stub reads its canned values positionally, so both
                # optional ones are passed in order: an absent helper output
                # is the empty string, which the stub answers as "no file".
                argv = [action, str(rc), helper_out or ""]
                if pid is not None:
                    argv.append(str(pid))
                call_env = dict(env)
                if extra_env:
                    call_env.update(extra_env)
                r = run([lua, ctrl_stub, ctrl_lua] + argv, call_env, cwd=tmp)
                if r.returncode != 0:
                    return {"PARSE": "exit %d: %r" % (
                        r.returncode, (r.stderr or "")[-200:])}
                fields = {}
                for line in (r.stdout or "").splitlines():
                    if "|" in line:
                        k, _, v = line.partition("|")
                        fields[k] = v
                return fields

            # The acceptance case: an init script that exited 1. Lua 5.1's
            # os.execute answers the raw system() status, so that is 256.
            for action in ("start", "stop", "restart"):
                f = ctrl_round(action, 256)
                resp = f.get("BODY")
                case("luci service %s answers ok:false when the init "
                     "script fails" % action,
                     resp is not None and '"ok":false' in resp
                     and '"action":"%s"' % action in resp
                     and not f.get("PARSE"),
                     "body=%r parse=%r" % (resp, f.get("PARSE")))
                case("luci service %s still runs the init script" % action,
                     ("/etc/init.d/9router-go %s" % action)
                     in (f.get("CMDS") or ""),
                     "cmds=%r" % (f.get("CMDS"),))
            # The success half: rc 0 keeps ok:true, so the verdict did not
            # turn every lifecycle answer red to hide the failures.
            for action in ("start", "stop", "restart"):
                f = ctrl_round(action, 0)
                resp = f.get("BODY")
                case("luci service %s answers ok:true when the init "
                     "script succeeds" % action,
                     resp is not None and '"ok":true' in resp
                     and not f.get("PARSE"),
                     "body=%r parse=%r" % (resp, f.get("PARSE")))
            # The other body branch: a pid file the stopped gateway left
            # behind. The same verdict has to reach it, because it is the
            # branch a failed stop lands in.
            f = ctrl_round("stop", 256, pid=4242)
            case("luci service stop answers ok:false when the init script "
                 "fails and a pid file is left",
                 '"ok":false' in (f.get("BODY") or "")
                 and '"pid":"4242"' in (f.get("BODY") or "")
                 and not f.get("PARSE"),
                 "body=%r parse=%r" % (f.get("BODY"), f.get("PARSE")))
            # 5f. the truncate window: the init truncates the pid file before
            # procd spawns the instance and the launcher writes the new pid
            # only after exec, so the state read immediately after a start
            # answers the stopped state for a gateway that is coming up — the
            # page paints it as stopped the moment it was started, and an
            # operator who clicks Stop after a failed-looking Start stops a
            # running service. The controller re-reads the state briefly after
            # a start or restart; the stub answers an empty pid file for the
            # first read and the live pid afterwards.
            f = ctrl_round("start", 0, "", "4242",
                           {"LUCI_STUB_PID_EMPTY_FIRST": "1"})
            case("a start whose pid file is empty on the first read answers "
                 "running with the pid the launcher wrote",
                 '"running":true' in (f.get("BODY") or "")
                 and '"pid":"4242"' in (f.get("BODY") or "")
                 and not f.get("PARSE"),
                 "body=%r parse=%r" % (f.get("BODY"), f.get("PARSE")))
            # A stop keeps the immediate answer: a gateway that is going down
            # has no pid to wait for, and the retry must not slow a stop into
            # a five-second wait.
            f = ctrl_round("stop", 0, "", "4242",
                           {"LUCI_STUB_PID_EMPTY_FIRST": "1"})
            case("a stop answers immediately, without the start retry wait",
                 '"pid":null' in (f.get("BODY") or "")
                 and "sleep" not in (f.get("CMDS") or "")
                 and not f.get("PARSE"),
                 "body=%r cmds=%r parse=%r" % (
                     f.get("BODY"), (f.get("CMDS") or "")[:200],
                     f.get("PARSE")))

        # The backup button's answer. run_backup maps the helper's exit
        # status to ok:, and the helper's lock refusal is a deliberate exit
        # 0: it backs off quietly so cron says nothing, and reports the
        # refusal in its output instead of a code. The page colours any
        # non-empty message green beside the status badge, so a backup that
        # did NOT run was reported as a successful one. The same stub above
        # loads the shipped controller text and answers with the two values a
        # real run produces — the helper's exit status and its captured
        # output.

            busy = ("9router-go-backup: another backup is running "
                    "(pid 4242), not starting")
            f = ctrl_round("backup", 0, busy)
            resp = f.get("BODY")
            case("luci backup answers ok:false when the lock refuses",
                 resp is not None and '"ok":false' in resp
                 and '"action":"backup"' in resp
                 and '"error":"9router-go-backup: another backup is running '
                 '(pid 4242), not starting"' in resp
                 and not f.get("PARSE"),
                 "body=%r parse=%r" % (resp, f.get("PARSE")))
            # The other documented refusal: a lock whose holder has not
            # written its pid yet. Same exit-0 shape, same demotion.
            starting = ("9router-go-backup: another backup is starting "
                        "(no pid recorded), not starting")
            f = ctrl_round("backup", 0, starting)
            case("luci backup answers ok:false when the lock has no pid yet",
                 '"ok":false' in (f.get("BODY") or "")
                 and not f.get("PARSE"),
                 "body=%r parse=%r" % (f.get("BODY"), f.get("PARSE")))
            # The control half: a backup that ran still answers ok:true, so
            # the demotion did not turn every backup red.
            saved = "/opt/9router-backups/9router-1.9.18.tar.gz"
            f = ctrl_round("backup", 0, saved)
            case("luci backup answers ok:true with the saved path",
                 '"ok":true' in (f.get("BODY") or "")
                 and ('"message":"%s"' % saved) in (f.get("BODY") or "")
                 and not f.get("PARSE"),
                 "body=%r parse=%r" % (f.get("BODY"), f.get("PARSE")))
            # And a helper that failed still answers ok:false, whatever its
            # output says.
            f = ctrl_round("backup", 256, "9router-go-backup: cannot copy the db")
            case("luci backup answers ok:false when the helper fails",
                 '"ok":false' in (f.get("BODY") or "")
                 and not f.get("PARSE"),
                 "body=%r parse=%r" % (f.get("BODY"), f.get("PARSE")))

        # 6. a real removal: stop, disable, cron and firewall rule out through
        # the init script's path, the program artifacts out of data_dir, and
        # the user's database, uploads and secret untouched.
        d = fresh_pkg("pkg-data-prerm-full")
        run_pkg(postinst_text, [], d)
        write(os.path.join(d, "bin", "cloudflared"), "tunnel helper\n", 0o755)
        write(os.path.join(d, "db", "data.sqlite"), "user database\n", 0o644)
        # A pid file the stopped gateway left behind: prerm must remove it, or
        # the LuCI page keeps reporting the removed package's gateway running.
        # `pidfile` was rebound above (the backup section's own path), so this
        # one is the init/prerm /var/run path retarget() rewrites.
        prerm_pidfile = os.path.join(varun_dir, "9router-go.pid")
        write(prerm_pidfile, "%d\n" % os.getpid(), 0o644)
        open(pkg_calls, "w").close()
        r = run_pkg(prerm_text, [], d,
                    extra=["cfg0001.name=9router-go-allow-lan",
                           "cfg0001.dest_port=20130"])
        calls = text_of(pkg_calls) or ""
        case("prerm stops and disables the service through the init script",
             "stop" in calls and "disable" in calls, "calls: %r" % (calls,))
        case("prerm removes the pid file", not os.path.exists(prerm_pidfile),
             "pidfile still present: %r" % (text_of(prerm_pidfile),))
        case("prerm removes the healthcheck cron entry through the init script",
             "sync_cron 0" in calls
             and "9router-go-healthcheck" not in (text_of(crontab) or "")
             and "operator-job" in (text_of(crontab) or ""),
             "calls: %r, cron: %r" % (calls, text_of(crontab)))
        case("prerm removes the LAN firewall rule",
             rules_named(db, "9router-go-allow-lan") == 0,
             "rules left: %d" % rules_named(db, "9router-go-allow-lan"))
        case("prerm removes the runtime copy and the tunnel helper",
             not os.path.exists(runtime_of(d))
             and not os.path.exists(os.path.join(d, "bin", "cloudflared"))
             and not os.path.isdir(os.path.join(d, "bin")),
             "bin: %r" % (sorted(os.listdir(os.path.join(d, "bin")))
                          if os.path.isdir(os.path.join(d, "bin")) else None,))
        case("prerm keeps the user's database and the version record",
             text_of(os.path.join(d, "db", "data.sqlite")) == "user database\n"
             and os.path.exists(version_file),
             "db: %r, record: %r" % (text_of(os.path.join(d, "db", "data.sqlite")),
                                     os.path.exists(version_file)))
        case("prerm exits 0", r.returncode == 0,
             "exit %d, stderr %r" % (r.returncode, r.stderr[-200:]))

        # 7-8. the IPKG_INSTROOT guard: opkg runs the script against the
        # staging root of the image being built, where none of these paths
        # exist, so the early exit is what keeps a package build from touching
        # the build host.
        d = fresh_pkg("pkg-data-instroot")
        r = run_pkg(postinst_text, [], d, instroot="/tmp/staging-root")
        case("postinst exits early under IPKG_INSTROOT",
             r.returncode == 0 and not os.path.exists(runtime_of(d))
             and not os.path.exists(version_file) and text_of(pkg_calls) == "",
             "exit %d, init calls: %r" % (r.returncode, text_of(pkg_calls)))
        run_pkg(postinst_text, [], d)
        installed_calls = text_of(pkg_calls)
        r = run_pkg(prerm_text, [], d, instroot="/tmp/staging-root")
        case("prerm exits early under IPKG_INSTROOT",
             r.returncode == 0 and text_of(pkg_calls) == installed_calls
             and os.path.isfile(runtime_of(d))
             and "9router-go-healthcheck" in (text_of(crontab) or ""),
             "exit %d, init calls: %r" % (r.returncode, text_of(pkg_calls)))

        # 9. The kiri suite must test the package VERSION names. Its package
        # pick used to be `ls | sort | tail -1`, and glob order is
        # lexicographic: '1' sorts below '9', so a dist dir holding exp.9 and
        # exp.10 handed back exp.9, the mismatch message called the older
        # file "the newest", and a VERSION naming exp.9 let the stale dir
        # pass. The filename is now built from VERSION, so a temp dir holding
        # both builds must select exp.10 — and must not name exp.9 on stderr.
        bash = shutil.which("bash")
        if not bash:
            print("SKIP: no bash on PATH (kiri package-pick cases)")
        else:
            scripts_dir = os.path.dirname(os.path.abspath(__file__))
            kiri_script = os.path.join(scripts_dir, "openwrt-kiri-test.sh")
            ipk_dir = os.path.join(tmp, "ipk")
            os.makedirs(ipk_dir, exist_ok=True)
            for name in ("9router-go_exp.9_x86_64.ipk",
                         "9router-go_exp.10_x86_64.ipk",
                         "luci-app-9router-go_exp.9_all.ipk",
                         "luci-app-9router-go_exp.10_all.ipk"):
                write(os.path.join(ipk_dir, name), "ipk\n", 0o644)
            tree = os.path.join(tmp, "kiri-tree")
            os.makedirs(tree, exist_ok=True)
            write(os.path.join(tree, "VERSION"), "exp.10\n", 0o644)
            # A stub kiri on PATH: it answers `image inspect`, which is what
            # lets the run reach the container start, and every other call
            # fails — so nothing boots and no image is pulled.
            kiri_stub = os.path.join(bindir, "kiri")
            write(kiri_stub,
                  "#!/bin/sh\n"
                  'case "$1" in image) exit 0 ;; esac\n'
                  "exit 1\n", 0o755)
            kiri_env = dict(os.environ)
            kiri_env["PATH"] = bindir + os.pathsep + kiri_env["PATH"]
            r = run([bash, kiri_script, "--ipk-dir", ipk_dir,
                     "--versions", "18.06.9"], kiri_env, cwd=tree)
            case("kiri suite tests the package VERSION names",
                 "9router-go_exp.10_x86_64.ipk" in (r.stdout or "")
                 and "exp.9" not in (r.stderr or "")
                 and "but VERSION names" not in (r.stderr or ""),
                 "exit %d, stdout=%r, stderr=%r" % (
                     r.returncode, (r.stdout or "")[-200:],
                     (r.stderr or "")[-200:]))

            # A dist dir holding only the gateway is the shape a half-failed
            # build leaves, and the suite used to walk straight into it: kiri
            # cp failed per release, opkg failed on an ipk that was never
            # copied, and the run ended FAILED with no line naming the
            # missing artifact or the command that makes it. The guard at
            # the package pick must name the file, the VERSION it expects
            # and the make command, and exit 1 before a container is built.
            ipk_dir2 = os.path.join(tmp, "ipk-partial")
            os.makedirs(ipk_dir2, exist_ok=True)
            write(os.path.join(ipk_dir2,
                               "9router-go_exp.10_x86_64.ipk"), "ipk\n", 0o644)
            tree2 = os.path.join(tmp, "kiri-tree-partial")
            os.makedirs(tree2, exist_ok=True)
            write(os.path.join(tree2, "VERSION"), "exp.10\n", 0o644)
            r = run([bash, kiri_script, "--ipk-dir", ipk_dir2,
                     "--versions", "18.06.9"], kiri_env, cwd=tree2)
            case("kiri suite names a missing luci ipk and exits",
                 r.returncode == 1
                 and "no luci-app-9router-go_exp.10_all.ipk" in (r.stderr or "")
                 and "VERSION names exp.10" in (r.stderr or "")
                 and "make ipk" in (r.stderr or "")
                 and "== OpenWrt 18.06.9 ==" not in (r.stdout or ""),
                 "exit %d, stderr=%r" % (
                     r.returncode, (r.stderr or "")[-300:]))

            # A red kiri run reported its FAIL lines with nothing beside
            # them: check_cmd ran "$@" >/dev/null 2>&1, so the opkg output,
            # the logread line and the /health answer the failing command
            # produced were discarded. The VM suite prints the captured
            # output of every failed check (scripts/openwrt-vm-test.py
            # check()) for exactly this reason, and check_cmd now does the
            # same. The stub below fails one check with a named reason and
            # passes everything the run needs to reach it.
            bindir3 = os.path.join(tmp, "bin-kiri-fail")
            os.makedirs(bindir3, exist_ok=True)
            kiri_fail_stub = os.path.join(bindir3, "kiri")
            write(kiri_fail_stub,
                  "#!/bin/sh\n"
                  "case \"$*\" in\n"
                  '  *"/etc/init.d/9router-go status"*)\n'
                  '    echo "kiri: exec failed: /etc/init.d/9router-go status: '
                  'not running" >&2\n'
                  "    exit 1 ;;\n"
                  '  *"openwrt_release"*) echo 18.06.9 ;;\n'
                  "esac\n"
                  "exit 0\n", 0o755)
            kiri_fail_env = dict(os.environ)
            kiri_fail_env["PATH"] = bindir3 + os.pathsep + kiri_fail_env["PATH"]
            r = run([bash, kiri_script, "--ipk-dir", ipk_dir,
                     "--versions", "18.06.9"], kiri_fail_env, cwd=tree)
            case("a failed kiri check prints the command's output",
                 "FAIL  service reports running" in (r.stdout or "")
                 and "kiri: exec failed: /etc/init.d/9router-go status: not running"
                 in (r.stdout or ""),
                 "exit %d, stdout=%r" % (r.returncode, (r.stdout or "")[-400:]))

            # The run's closing line said "FAILED: at least one release did
            # not pass" and named nothing: with six releases in the default
            # list the reader cannot tell which one failed without scrolling
            # the whole log, while the harness and the VM suite both name
            # their failures. The stub below runs a green release and a red
            # one — the red is the service-status check on the 19.07.10
            # container — so the summary must name 19.07.10, tally both
            # releases one line each, and exit 1.
            bindir4 = os.path.join(tmp, "bin-kiri-summary")
            os.makedirs(bindir4, exist_ok=True)
            kiri_sum_stub = os.path.join(bindir4, "kiri")
            # $MARKER is the removed state: `opkg remove` creates it, which is
            # how the stub tells the two identical `grep -c 9router-go-
            # healthcheck` calls (one before removal, one after) apart.
            kiri_sum_env = dict(os.environ)
            kiri_sum_env["PATH"] = bindir4 + os.pathsep + kiri_sum_env["PATH"]
            kiri_sum_env["MARKER"] = sh_path(
                os.path.join(tmp, "kiri-removed"))
            write(kiri_sum_stub,
                  "#!/bin/sh\n"
                  "case \"$*\" in\n"
                  '  *"run -d --name"*)\n'
                  '    rm -f "$MARKER" ;;\n'
                  '  *"opkg remove"*)\n'
                  '    : > "$MARKER" ;;\n'
                  '  *"grep -c 9router-go-healthcheck"*)\n'
                  '    if [ -f "$MARKER" ]; then echo 0; else echo 1; fi ;;\n'
                  '  *"9router-kiri-19-07-10"*"/etc/init.d/9router-go status"*)\n'
                  "    exit 1 ;;\n"
                  '  *"opkg install"*) echo "Configuring 9router-go" ;;\n'
                  '  *"DISTRIB_RELEASE"*) echo 18.06.9 ;;\n'
                  '  *"9router-go-feed status"*) echo "not registered" ;;\n'
                  '  *"/health"*)\n'
                  '    [ -f "$MARKER" ] && exit 1 ;;\n'
                  "esac\n"
                  "exit 0\n", 0o755)
            r = run([bash, kiri_script, "--ipk-dir", ipk_dir,
                     "--versions", "18.06.9 19.07.10"],
                    kiri_sum_env, cwd=tree)
            case("the kiri summary names the release that failed",
                 r.returncode == 1
                 and "FAILED: 19.07.10" in (r.stderr or "")
                 and "FAILED: 18.06.9" not in (r.stderr or "")
                 and "at least one release did not pass" not in (r.stderr or "")
                 and "  18.06.9    PASS" in (r.stdout or "")
                 and "  19.07.10   FAIL" in (r.stdout or ""),
                 "exit %d, stdout=%r, stderr=%r"
                 % (r.returncode, (r.stdout or "")[-400:],
                    (r.stderr or "")[-200:]))
        # 10. bump-version.sh must refuse a version that is not newer than
        # VERSION, and must not write anything before the manifest edit is
        # validated. It checked shape only and wrote VERSION first:
        # `bump-version.sh 1.9.16` after 1.9.17 rewrote VERSION backwards and
        # moved the stable manifest back with it, and a failed sed left the
        # tree on the new VERSION with the old manifest — the split state the
        # release gate rejects. The script cds to its own repository root, so
        # it is copied into a temp tree before it runs.
        bump_bin = shutil.which("bash")
        if not bump_bin:
            print("SKIP: no bash on PATH (bump-version cases)")
        else:
            scripts_dir = os.path.dirname(os.path.abspath(__file__))
            bump_src = os.path.join(scripts_dir, "bump-version.sh")
            bump_tree = os.path.join(tmp, "bump-tree")
            os.makedirs(os.path.join(bump_tree, "scripts"), exist_ok=True)
            shutil.copy2(bump_src,
                         os.path.join(bump_tree, "scripts", "bump-version.sh"))
            version_text = "1.9.18-exp.11"
            manifest_text = ('{\n  "latestVersion": "1.9.17"\n}\n')
            version_path = os.path.join(bump_tree, "VERSION")
            manifest_path = os.path.join(bump_tree, "version.json")
            write(version_path, version_text, 0o644)
            write(manifest_path, manifest_text, 0o644)
            bump_env = dict(os.environ)
            bump_script = os.path.join(bump_tree, "scripts", "bump-version.sh")

            def bump(version):
                return run([bump_bin, bump_script, version], bump_env, cwd=tmp)

            # The acceptance case: a lower release line is refused and both
            # files are byte-identical afterwards.
            r = bump("1.9.17")
            case("bump-version.sh refuses a version that is not newer than VERSION",
                 r.returncode == 1
                 and open(version_path).read() == version_text
                 and open(manifest_path).read() == manifest_text,
                 "exit %d, VERSION=%r, version.json=%r, stderr=%r" % (
                     r.returncode, open(version_path).read(),
                     open(manifest_path).read(), (r.stderr or "")[-200:]))
            # The other refusal the comparator owns: a lower -exp.N on the
            # same line is also a downgrade.
            r = bump("1.9.18-exp.10")
            case("bump-version.sh refuses a lower exp number on the same line",
                 r.returncode == 1
                 and open(version_path).read() == version_text
                 and open(manifest_path).read() == manifest_text,
                 "exit %d, stderr=%r" % (r.returncode, (r.stderr or "")[-200:]))
            # The comparator is not a wall: the stable tag that graduates the
            # experimental line moves both files.
            r = bump("1.9.18")
            case("bump-version.sh graduates the experimental line to a stable VERSION",
                 r.returncode == 0
                 and open(version_path).read().strip() == "1.9.18"
                 and '"latestVersion": "1.9.18"' in open(manifest_path).read(),
                 "exit %d, VERSION=%r, version.json=%r, stderr=%r" % (
                     r.returncode, open(version_path).read(),
                     open(manifest_path).read(), (r.stderr or "")[-200:]))

            # release.sh's has_pending_fragments counted any non-README name
            # under .changes/*.md as pending — a directory or an unreadable
            # file included — while the Go reader (internal/changelogfrag)
            # folds only regular, readable, non-empty fragments and skips the
            # rest. A .changes/2026-notes.md directory therefore planned a
            # `make changelog-merge` that answered "no fragments to merge" and
            # exited 1 after bump-version.sh had already rewritten VERSION and
            # version.json: a half-bumped tree and a red release gate. The
            # script cds to its own repository root, so it runs here in a temp
            # git tree with a stubbed curl, exactly like the bump cases above.
            release_git = shutil.which("git")
            if not release_git:
                print("SKIP: no git on PATH (release fragment cases)")
            else:
                release_src = os.path.join(scripts_dir, "release.sh")
                release_tree = os.path.join(tmp, "release-tree")
                os.makedirs(os.path.join(release_tree, "scripts"),
                            exist_ok=True)
                shutil.copy2(release_src, os.path.join(release_tree, "scripts",
                                                       "release.sh"))
                release_version = os.path.join(release_tree, "VERSION")
                write(release_version, "1.9.18-exp.11\n", 0o644)
                os.makedirs(os.path.join(release_tree, ".changes"),
                            exist_ok=True)
                write(os.path.join(release_tree, ".changes", "README.md"),
                      "# fragments\n", 0o644)
                run([release_git, "init", "-q", "-b", "main"],
                    bump_env, cwd=release_tree)
                release_bin = os.path.join(tmp, "bin-release")
                os.makedirs(release_bin, exist_ok=True)
                write(os.path.join(release_bin, "curl"),
                      "#!/bin/sh\nexit 0\n", 0o755)
                release_env = dict(bump_env)
                release_env["PATH"] = release_bin + os.pathsep + \
                    release_env["PATH"]
                release_sh = os.path.join(release_tree, "scripts",
                                          "release.sh")

                def release_dry(version="1.9.19"):
                    return run([bump_bin, release_sh, "--dry-run", version],
                               release_env, cwd=tmp)

                # The refusal: the directory is named, the run exits 1, and
                # the version file is byte-identical afterwards.
                notes_dir = os.path.join(release_tree, ".changes",
                                         "2026-notes.md")
                os.makedirs(notes_dir, exist_ok=True)
                write(os.path.join(notes_dir, "notes.txt"), "scratch\n", 0o644)
                r = release_dry()
                case("release.sh refuses a .changes/ directory no reader can fold",
                     r.returncode == 1
                     and "2026-notes.md" in (r.stderr or "")
                     and open(release_version).read() == "1.9.18-exp.11\n",
                     "exit %d, stderr=%r" % (
                         r.returncode, (r.stderr or "")[-300:]))
                # The count still agrees the other way: a readable fragment
                # plans the fold.
                shutil.rmtree(notes_dir)
                write(os.path.join(release_tree, ".changes", "999-a-fix.md"),
                      "### a fix\n\n- a line\n", 0o644)
                r = release_dry()
                case("release.sh still plans a fold for a readable fragment",
                     r.returncode == 0
                     and "fold pending fragments" in (r.stdout or ""),
                     "exit %d, stdout=%r" % (
                         r.returncode, (r.stdout or "")[-300:]))
                # A zero-byte fragment folds to nothing — the Go reader skips
                # an empty body — so it must not plan a fold either.
                os.remove(os.path.join(release_tree, ".changes",
                                       "999-a-fix.md"))
                write(os.path.join(release_tree, ".changes", "999-empty.md"),
                      "", 0o644)
                r = release_dry()
                case("release.sh reports no pending fragments for an empty fragment",
                     r.returncode == 0
                     and "no pending fragments" in (r.stdout or ""),
                     "exit %d, stdout=%r" % (
                         r.returncode, (r.stdout or "")[-300:]))
                os.remove(os.path.join(release_tree, ".changes",
                                       "999-empty.md"))
                r = release_dry()
                case("release.sh reports no pending fragments for README only",
                     r.returncode == 0
                     and "no pending fragments" in (r.stdout or ""),
                     "exit %d, stdout=%r" % (
                         r.returncode, (r.stdout or "")[-300:]))

        # 9q. The one-shot release fetches ride a retry, the way
        # build-ipk.yml's module cache does. upstream-release-check.sh's two
        # `gh api` calls died on the first 5xx (killing the watcher), and the
        # bare `curl -fsSL` fetches in the Makefile, gateway-release.yml,
        # upstream-release-check.sh and openwrt-kiri-test.sh died the same
        # way. The script is driven here with stubbed gh and curl that fail
        # once and then answer, so the run completes on the retry; a stub
        # that never answers still fails loudly.
        up_bin = shutil.which("bash")
        if not up_bin:
            print("SKIP: no bash on PATH (upstream-release-check cases)")
        else:
            scripts_dir = os.path.dirname(os.path.abspath(__file__))
            repo_root = os.path.dirname(scripts_dir)
            up_src = os.path.join(scripts_dir, "upstream-release-check.sh")
            up_tree = os.path.join(tmp, "upstream-tree")
            os.makedirs(os.path.join(up_tree, "scripts"), exist_ok=True)
            shutil.copy2(up_src, os.path.join(up_tree, "scripts",
                                              "upstream-release-check.sh"))
            up_script = os.path.join(up_tree, "scripts",
                                     "upstream-release-check.sh")
            write(os.path.join(up_tree, "VERSION"), "1.9.18\n", 0o644)
            write(os.path.join(up_tree, "version.json"),
                  '{\n  "latestVersion": "1.9.17"\n}\n', 0o644)
            up_bin_dir = os.path.join(tmp, "bin-upstream")
            os.makedirs(up_bin_dir, exist_ok=True)
            gh_state = os.path.join(tmp, "gh_stub_state")
            curl_state = os.path.join(tmp, "curl_stub_state")
            write(os.path.join(up_bin_dir, "gh"),
                  "#!/bin/sh\n"
                  'state="' + sh_path(gh_state) + '"\n'
                  'mode=$(cat "$state" 2>/dev/null || echo ok)\n'
                  'case "$1 $2" in\n'
                  '  "api repos/"*)\n'
                  '    n=$(( $(cat "$state.count" 2>/dev/null || echo 0) + 1 ))\n'
                  '    echo "$n" > "$state.count"\n'
                  '    if [ "$mode" = always-fail ]; then exit 1; fi\n'
                  '    if [ "$mode" = fail-once ] && [ "$n" -eq 1 ]; then exit 1; fi\n'
                  '    case "$*" in\n'
                  '      *releases?per_page=100*)\n'
                  "        printf '%s' '[{\"tag_name\":\"v1.9.19\",\"draft\":false,\"prerelease\":false},"
                  "{\"tag_name\":\"v1.9.20-exp.1\",\"draft\":false,\"prerelease\":true}]'\n"
                  '        ;;\n'
                  '      *releases/tags/v1.9.19*|*releases/tags/v1.9.20-exp.1*)\n'
                  "        printf '%s' '{\"assets\":[{\"name\":\"9router-go-linux-amd64\","
                  "\"browser_download_url\":\"https://assets.invalid/9router-go-linux-amd64\"},"
                  "{\"name\":\"9router-go-linux-arm64\","
                  "\"browser_download_url\":\"https://assets.invalid/9router-go-linux-arm64\"}]}'\n"
                  '        ;;\n'
                  '    esac\n'
                  '    ;;\n'
                  '  "repo view"*|*"repo view"*)\n'
                  '    echo "9router-go/openwrt"\n'
                  '    ;;\n'
                  '  *) : ;;\n'
                  'esac\n',
                  0o755)
            write(os.path.join(up_bin_dir, "curl"),
                  "#!/bin/sh\n"
                  'state="' + sh_path(curl_state) + '"\n'
                  'mode=$(cat "$state" 2>/dev/null || echo ok)\n'
                  'n=$(( $(cat "$state.count" 2>/dev/null || echo 0) + 1 ))\n'
                  'echo "$n" > "$state.count"\n'
                  'if [ "$mode" = always-fail ]; then exit 7; fi\n'
                  'if [ "$mode" = fail-once ] && [ "$n" -eq 1 ]; then exit 7; fi\n'
                  'out=""\n'
                  'prev=""\n'
                  'for a in "$@"; do\n'
                  '  if [ "$prev" = -o ]; then out="$a"; fi\n'
                  '  prev="$a"\n'
                  'done\n'
                  'case "$*" in\n'
                  '  *arm64*)\n'
                  "    printf '\\177ELF\\002\\001\\001\\000\\000\\000\\000\\000\\000\\000\\000\\000\\002\\000\\267\\000' > \"$out\"\n"
                  '    ;;\n'
                  '  *)\n'
                  "    printf '\\177ELF\\002\\001\\001\\000\\000\\000\\000\\000\\000\\000\\000\\000\\002\\000\\076\\000' > \"$out\"\n"
                  '    ;;\n'
                  'esac\n',
                  0o755)
            up_env = dict(os.environ)
            up_env["PATH"] = up_bin_dir + os.pathsep + up_env["PATH"]

            def upstream_run(gh_mode, curl_mode):
                write(gh_state, gh_mode, 0o644)
                write(curl_state, curl_mode, 0o644)
                for state in (gh_state, curl_state):
                    if os.path.exists(state + ".count"):
                        os.remove(state + ".count")
                return run([up_bin, up_script, "--dry-run", "--tag", "1.9.19",
                            "--tag-exp", "1.9.20-exp.1",
                            "--upstream", "luqman-v1/9router-go"],
                           up_env, cwd=tmp)

            r = upstream_run("fail-once", "fail-once")
            case("upstream-release-check completes when the first gh api and curl fail once",
                 r.returncode == 0
                 and ("stable:       upstream v1.9.19, version.json 1.9.17"
                      " -> behind") in (r.stdout or "")
                 and ("experimental: upstream v1.9.20-exp.1, VERSION 1.9.18"
                      " -> behind") in (r.stdout or "")
                 and "would open an issue" in (r.stdout or ""),
                 "exit %d, stdout=%r, stderr=%r"
                 % (r.returncode, (r.stdout or "")[-300:], (r.stderr or "")[-300:]))
            r = upstream_run("always-fail", "ok")
            case("upstream-release-check still fails loudly when gh api never answers",
                 r.returncode != 0
                 and "could not list releases" in (r.stderr or ""),
                 "exit %d, stderr=%r" % (r.returncode, (r.stderr or "")[-300:]))
            # The other fetch sites are text-gated: the retry flag rides each
            # one, and the script's two gh api calls each get the loop.
            makefile_text = text_of(os.path.join(repo_root, "Makefile")) or ""
            case("the Makefile's three release fetches ride a retry",
                 makefile_text.count(
                     "curl -fsSL --retry 3 --retry-delay 2") == 3,
                 "found %d retried fetches"
                 % makefile_text.count("curl -fsSL --retry 3 --retry-delay 2"))
            gateway_text = (text_of(os.path.join(
                repo_root, ".github", "workflows",
                "gateway-release.yml")) or "")
            case("gateway-release.yml's release probe rides a retry",
                 gateway_text.count(
                     "curl -fsSL --retry 3 --retry-delay 2") == 1,
                 "found %d retried fetches"
                 % gateway_text.count("curl -fsSL --retry 3 --retry-delay 2"))
            upstream_text = text_of(up_src) or ""
            case("upstream-release-check.sh's range fetch rides a retry",
                 "curl -fsSL --retry 3 --retry-delay 2 -r 0-19"
                 in upstream_text,
                 "fetch line: %r"
                 % next((l for l in upstream_text.splitlines()
                         if "curl -fsSL" in l), ""))
            case("upstream-release-check.sh's two gh api calls ride a retry loop",
                 upstream_text.count("for attempt in 1 2 3") == 2,
                 "found %d retry loops"
                 % upstream_text.count("for attempt in 1 2 3"))
            kiri_text = (text_of(os.path.join(
                repo_root, "scripts", "openwrt-kiri-test.sh")) or "")
            case("openwrt-kiri-test.sh's image import rides a retry",
                 'curl -fsSL --retry 3 --retry-delay 2 "$url"' in kiri_text,
                 "import line: %r"
                 % next((l for l in kiri_text.splitlines()
                         if "curl -fsSL" in l), ""))

    # 11. the enabled gate returns 0 before the firewall reconcile, so a
        # disabled service still commits the 9router-go-allow-lan rule: it
        # survives every boot and only prerm or an explicit open_lan=0 start
        # removes it, against the doc's promise that the rule follows the
        # option in both directions.
        start(1, "20130")
        case("open_lan=1 installs the rule the disabled case measures against",
             rules_named(db, "9router-go-allow-lan") == 1,
             "found %d rules" % rules_named(db, "9router-go-allow-lan"))
        r = start(1, "20130", enabled='0')
        case("a disabled service removes the LAN rule",
             rules_named(db, "9router-go-allow-lan") == 0,
             "found %d rules" % rules_named(db, "9router-go-allow-lan"))
        case("a disabled start does not abort",
             r.returncode == 0,
             "exit %d, stderr %r" % (r.returncode, r.stderr[-200:]))
    # 12. the same early return skips sync_cron and sync_backup_cron, so a
        # gateway disabled via `option enabled 0` keeps both crontab
        # entries: the probe runs once a minute against a service that is
        # deliberately down, and the scheduled backup keeps rewriting
        # /etc/9router-go/backup forever. The entries are owned by this
        # script, not by the process, so the disabled branch removes them.
        start(1, "20130", healthcheck='1', backup_schedule='daily',
              backup_time='04:15')
        case("the cron entries the disabled case removes are installed",
             len(owned("healthcheck")) == 1 and len(owned("backup")) == 1,
             "lines: %r" % (cron_lines(),))
        r = start(1, "20130", healthcheck='1', backup_schedule='daily',
                  backup_time='04:15', enabled='0')
        case("a disabled service removes the healthcheck cron line",
             not owned("healthcheck"), "lines: %r" % (cron_lines(),))
        case("a disabled service removes the backup cron line",
             not owned("backup"), "lines: %r" % (cron_lines(),))
        case("a disabled service leaves the operator's own cron jobs",
             "operator-job" in open(crontab).read(),
             "operator job lost:\n%s" % open(crontab).read())
        case("a disabled cron removal does not abort start",
             r.returncode == 0,
             "exit %d, stderr %r" % (r.returncode, r.stderr[-200:]))
    # 14. log_file is exported whenever non-empty, with none of the guards
        # port/host/mem_limit carry: the gateway opens it with O_CREATE
        # relative to its cwd (/ for a procd instance), so a value like
        # gateway.log lands at /gateway.log — a flash write on a
        # wear-sensitive device, gone on reboot, while the option claims it
        # is being written.
        before = len(open(logger_file).read()) if os.path.exists(logger_file) else 0
        r = start(0, "20131", log_file='gateway.log')
        case("a relative log_file exports no LOG_FILE", "LOG_FILE" not in r.procd,
             "procd params: %r" % (r.procd,))
        logged = open(logger_file).read() if os.path.exists(logger_file) else ""
        case("a relative log_file logs the refusal once",
             len([l for l in logged.splitlines()
                  if "not an absolute path" in l]) == 1,
             "new logger lines: %r" % (logged[before:],))
        case("a relative log_file does not abort start", r.returncode == 0,
             "exit %d, stderr %r" % (r.returncode, r.stderr[-200:]))
    # 15. with no /etc/config/firewall both firewall functions return 0
        # silently: an image with no firewall package, or a config deleted
        # by hand, has open_lan=1 report a successful start with LAN access
        # still closed and open_lan=0 report success with nothing removed.
        # The only evidence either way is the rule the operator cannot
        # see, so each early return has to say what it skipped.
        before = len(open(logger_file).read()) if os.path.exists(logger_file) else 0
        write(firewall_cfg, "config defaults\n\toption input 'REJECT'\n", 0o644)
        os.remove(firewall_cfg)
        r = start(1, "20130")
        logged = open(logger_file).read() if os.path.exists(logger_file) else ""
        new = logged[before:]
        case("open_lan=1 without a firewall config logs one line",
             len([l for l in new.splitlines() if "/firewall" in l]) == 1,
             "new logger lines: %r" % (new,))
        case("open_lan=1 without a firewall config names the port",
             "20130" in new, "new logger lines: %r" % (new,))
        case("open_lan=1 without a firewall config does not abort start",
             r.returncode == 0,
             "exit %d, stderr %r" % (r.returncode, r.stderr[-200:]))
        before = len(logged)
        r = start(0, "20130")
        logged = open(logger_file).read() if os.path.exists(logger_file) else ""
        new = logged[before:]
        case("open_lan=0 without a firewall config logs one line",
             len([l for l in new.splitlines() if "/firewall" in l]) == 1,
             "new logger lines: %r" % (new,))
        case("open_lan=0 without a firewall config does not abort start",
             r.returncode == 0,
             "exit %d, stderr %r" % (r.returncode, r.stderr[-200:]))
        write(firewall_cfg, "config defaults\n\toption input 'REJECT'\n", 0o644)
    # 18. a gateway that cannot start is restarted every threshold minutes
        # forever with no throttle: the shipped healthcheck_backoff=0 armed no
        # window and carried no throttle either, so an unstartable binary was
        # restarted from cron on every run of failures, with no procd part in
        # the decision - the case the status gate comment says the restart
        # exists to avoid. The default threshold is 3 and the default backoff
        # is 0 here, which is the configuration the defect ships.
        backoff_state()
        before = len(open(logger_file).read()) if os.path.exists(logger_file) else 0
        open(restart_log, "w").close()
        envR = dict(env2)
        write(status, "1\n", 0o644)
        for _ in range(6):
            r = run([sh, hc_path], envR)
        restarts = [l for l in open(restart_log).read().splitlines() if l.strip()]
        marked = (open(restart_marker).read().strip()
                  if os.path.exists(restart_marker) else "")
        logged = open(logger_file).read() if os.path.exists(logger_file) else ""
        new = logged[before:]
        case("an unstartable gateway is restarted at most once per window",
             r.returncode == 0 and len(restarts) == 1
             and marked.isdigit() and int(marked) <= int(time.time())
             and "restart throttled" in new,
             "rc %d, restarts %r, marker %r, new log %r"
             % (r.returncode, restarts, marked, new))
        case("the throttled run keeps probing the wedged gateway",
             os.path.exists(wget_args)
             and len([l for l in new.splitlines()
                      if "health check failed (1/3)" in l]) == 2,
             "wget %r, new log %r" % (os.path.exists(wget_args), new))
        case("the throttled run leaves stderr clean", r.stderr.strip() == "",
             "stderr: %r" % (r.stderr[-200:],))
        # A configured backoff longer than the threshold still sets the
        # window: the window is the larger of the two, and this case has to
        # keep holding with an operator's 10 minutes against the shipped 3.
        backoff_state()
        envR2 = dict(env2)
        envR2["UCI_BACKOFF"] = "10"
        write(status, "1\n", 0o644)
        open(restart_log, "w").close()
        for _ in range(6):
            run([sh, hc_path], envR2)
        restarts = [l for l in open(restart_log).read().splitlines() if l.strip()]
        armed = open(backoff_file).read().strip() if os.path.exists(backoff_file) else ""
        case("a configured backoff longer than the threshold still holds",
             len(restarts) == 1 and armed.isdigit()
             and 540 <= int(armed) - int(time.time()) <= 660,
             "restarts %r, marker %r (%d minutes out)" % (
                 restarts, armed, (int(armed) - int(time.time())) // 60
                 if armed.isdigit() else -1))
        # A gateway that recovers inside the window is not punished for it:
        # the healthy probe clears the marker, so the next wedge restarts.
        backoff_state()
        open(restart_log, "w").close()
        for _ in range(3):
            run([sh, hc_path], envR)
        write(status, "0\n", 0o644)
        r = run([sh, hc_path], envR)
        case("a healthy probe clears the restart throttle",
             not os.path.exists(restart_marker) and r.returncode == 0,
             "marker %r" % (os.path.exists(restart_marker),))
        # 18a. the restart's status used to be discarded and the quiet window
        # armed anyway: the init's start_service answers 1 when it cannot
        # mkdir the data dir, so a failed restart left the gateway wedged AND
        # suppressed the probe that would have retried, for BACKOFF minutes,
        # with no log line - and BACKOFF > 0 is exactly what an operator sets
        # because the gateway needs time to come up. The status is captured,
        # the failure logged, and both windows armed only on success.
        backoff_state()
        envF = dict(env2)
        envF["UCI_BACKOFF"] = "10"
        envF["INITD_RESTART_RC"] = "1"
        write(status, "1\n", 0o644)
        open(restart_log, "w").close()
        before = len(open(logger_file).read()) if os.path.exists(logger_file) else 0
        for _ in range(4):
            r = run([sh, hc_path], envF)
        restarts = [l for l in open(restart_log).read().splitlines() if l.strip()]
        armed = open(backoff_file).read().strip() if os.path.exists(backoff_file) else ""
        new = (open(logger_file).read() if os.path.exists(logger_file) else "")[before:]
        case("a failed restart logs, arms no window, and leaves the throttle unset",
             r.returncode == 0 and len(restarts) == 1
             and not os.path.exists(restart_marker) and armed == ""
             and "restart failed" in new,
             "rc %d, restarts %r, marker %r, armed %r, new %r"
             % (r.returncode, restarts, os.path.exists(restart_marker), armed, new))
        # and the watchdog used to read the threshold, timeout and backoff
        # options (uci forks), evaluate the backoff file and fork the init.d
        # status call before the healthcheck and enabled switches told it
        # there was nothing to do. The switches are read first, so a disabled
        # watchdog forks nothing: the stub's invocation counter stays empty
        # and the only uci read left is the switch itself.
        backoff_state()
        envD = dict(env2)
        envD["UCI_HEALTHCHECK"] = "0"
        write(status, "1\n", 0o644)
        uci_calls = os.path.join(tmp, "uci-calls.log")
        envD["UCI_CALLS"] = uci_calls
        if os.path.exists(initd_calls):
            os.remove(initd_calls)
        for _ in range(3):
            r = run([sh, hc_path], envD)
        calls = open(initd_calls).read() if os.path.exists(initd_calls) else ""
        reads = open(uci_calls).read() if os.path.exists(uci_calls) else ""
        case("a disabled watchdog forks neither the option reads nor the init script",
             r.returncode == 0 and calls.strip() == ""
             and not os.path.exists(wget_args)
             and reads.count("healthcheck\n") == 3
             and "enabled" not in reads and "healthcheck_threshold" not in reads
             and "healthcheck_backoff" not in reads,
             "rc %d, init calls %r, uci reads %r"
             % (r.returncode, calls.strip(), reads))
    # 19. a clock step backwards can leave the probe suppressed for hours or
        # days: the quiet window was honoured whenever now was below the
        # stored expiry, with no upper bound, so an NTP correction after the
        # restart left an expiry far in the future and every probe exited 0
        # while a wedged gateway stayed wedged. The marker is written as
        # now + BACKOFF*60, so a value past that is not one the script armed.
        backoff_state()
        envC = dict(env2)
        envC["UCI_BACKOFF"] = "10"
        arm_backoff(600 + 3600)
        write(status, "1\n", 0o644)
        r = run([sh, hc_path], envC)
        got = open(counter).read().strip() if os.path.exists(counter) else None
        case("a backoff file beyond the window does not suppress the probe",
             r.returncode == 0 and got == "1" and os.path.exists(wget_args),
             "rc %d, counter %r, wget %r"
             % (r.returncode, got, os.path.exists(wget_args)))
        # The clamp is a bound, not a removal: a window the script itself
        # armed - exactly now + BACKOFF*60 out - still suppresses the probe.
        backoff_state()
        arm_backoff(600)
        r = run([sh, hc_path], envC)
        case("a backoff file at the window edge still suppresses the probe",
             r.returncode == 0 and not os.path.exists(wget_args)
             and not os.path.exists(counter),
             "rc %d, wget %r, counter %r"
             % (r.returncode, os.path.exists(wget_args),
                os.path.exists(counter)))
    # 20. healthcheck_timeout=99999 is accepted and can block the scheduled
        # backup for up to 27 hours: the magnitude bound only rejects
        # six-or-more digits, so the value passed into wget -T, and busybox
        # crond runs its jobs one at a time - one stuck probe blocked the
        # backup behind it. The deadline is bounded to the cron interval.
        backoff_state()
        envTO = dict(env2)
        envTO["UCI_TIMEOUT"] = "99999"
        write(status, "1\n", 0o644)
        r = run([sh, hc_path], envTO)
        probed = open(wget_args).read().strip() if os.path.exists(wget_args) else ""
        case("an oversized healthcheck_timeout probes with a 60-second deadline",
             "-T 60 " in probed and probed.endswith(":20130/health"),
             "probed: %r" % (probed,))
        case("the timeout ceiling leaves stderr clean",
             r.returncode == 0 and r.stderr.strip() == "",
             "rc %d, stderr %r" % (r.returncode, r.stderr[-200:]))
        # The ceiling is a bound, not a rewrite: a deadline inside it is what
        # the operator typed.
        backoff_state()
        envTO2 = dict(env2)
        envTO2["UCI_TIMEOUT"] = "30"
        r = run([sh, hc_path], envTO2)
        probed = open(wget_args).read().strip() if os.path.exists(wget_args) else ""
        case("a healthcheck_timeout inside the ceiling passes through unchanged",
             "-T 30 " in probed and probed.endswith(":20130/health"),
             "probed: %r" % (probed,))
        backoff_state()
        write(status, "1\n", 0o644)

    # 16. a failed uci commit is swallowed, then the firewall reload runs on
        # the uncommitted config anyway: a read-only /etc or a full overlay
        # leaves FW_CHANGED reporting a change while the reload loads the
        # previous committed config, and start_service exits 0 claiming the
        # rule allows the port. The rule vanishes on the next boot with no
        # trace.
        # A port the rule in the stub config does not carry, so the start
        # below really changes something and FW_CHANGED is 1: a case that
        # reconciled nothing would leave the commit (and the reload) unrun
        # for a reason the defect has nothing to do with.
        reload_log = os.path.join(tmp, "fw-reload.log")
        write(reload_log, "", 0o644)
        env["FW_RELOAD_LOG"] = reload_log
        env["UCI_COMMIT_FAIL"] = "1"
        before = len(open(logger_file).read()) if os.path.exists(logger_file) else 0
        r = start(1, "20199")
        del env["UCI_COMMIT_FAIL"]
        logged = open(logger_file).read() if os.path.exists(logger_file) else ""
        new = logged[before:]
        case("a failed uci commit leaves the firewall reload unrun",
             os.path.getsize(reload_log) == 0,
             "reload log: %r" % (open(reload_log).read(),))
        case("a failed uci commit makes start_service answer non-zero",
             r.returncode != 0,
             "exit %d, stderr %r" % (r.returncode, r.stderr[-200:]))
        case("a failed uci commit is logged",
             "commit" in new, "new logger lines: %r" % (new,))
        # The other side: a commit that succeeds still reloads and still
        # reports success, so the guard cannot cost a healthy start.
        r = start(1, "20198")
        case("a committed rule still reloads the firewall",
             os.path.getsize(reload_log) > 0 and r.returncode == 0,
             "reload log: %r, exit %d" % (open(reload_log).read(), r.returncode))
        del env["FW_RELOAD_LOG"]

        # The removal direction carried the same defect before its guard, and
        # it is the worse of the two: firewall_disallow_lan discarded the
        # commit status and logged the removal anyway, so a commit that cannot
        # be saved left every rule this package owns in the committed config
        # — reachable from the LAN again after the next boot — while
        # start_service answered 0 and logread said the LAN was closed.
        env["UCI_COMMIT_FAIL"] = "1"
        before = len(open(logger_file).read()) if os.path.exists(logger_file) else 0
        r = start(0, "20198")
        del env["UCI_COMMIT_FAIL"]
        new = (open(logger_file).read()
               if os.path.exists(logger_file) else "")[before:]
        case("a failed uci commit makes the removal answer non-zero",
             r.returncode != 0,
             "exit %d, stderr %r" % (r.returncode, r.stderr[-200:]))
        case("a failed uci commit on the removal path is logged",
             "cannot commit" in new, "new logger lines: %r" % (new,))
        # The swallowed status logged a success that did not happen: nothing
        # may claim a removal the commit could not save.
        case("a failed uci commit reports no successful removal",
             "LAN firewall rule removed" not in new,
             "new logger lines: %r" % (new,))
        # Leave the config as the allow path's cases left it, so the cases
        # below run against the same rule this section started with.
        start(1, "20198")

# 21. a single failed grep in conf_write destroys the operator's
        # entire keep list: grep exits 2 on a read error or a bad pattern, and
        # the `|| : > tmp` branch then hands an empty file to the cat that
        # replaces /etc/sysupgrade.conf - one failed grep wipes the keep set,
        # the function returns 0 and the install prints success. The comment
        # above the function assumed a missing file was the only failure mode.
        # The guards around the call read the same file, so only the function's
        # own read can fail there; it is driven here against a write-only file
        # (grep cannot read it, the replacing cat can still write it).
        conf_fn = re.search(r"conf_write\(\) \{.*?\n\}\n",
                            open(os.path.join(src, "postinst")).read(), re.S)
        if not conf_fn:
            case("the shipped postinst carries conf_write", False,
                 "conf_write not found in postinst")
        else:
            cw_path = os.path.join(tmp, "conf-write.sh")
            write(cw_path, retarget_pkg(conf_fn.group(0))
                  + '\nconf_write "^/mnt/old/db$" "^/mnt/old/uploads$"\n')
            kept = ["# files sysupgrade must keep", "/mnt/old/db",
                    "/mnt/old/uploads"]
            write(pkg_sysupgrade, "\n".join(kept) + "\n", 0o644)
            os.chmod(pkg_sysupgrade, 0o200)
            before = (len(open(logger_file).read())
                      if os.path.exists(logger_file) else 0)
            r = run([sh, cw_path], env, cwd=tmp)
            os.chmod(pkg_sysupgrade, 0o644)
            logged = (open(logger_file).read()
                      if os.path.exists(logger_file) else "")
            new = logged[before:]
            after = [l for l in open(pkg_sysupgrade).read().splitlines() if l]
            case("a conf_write read failure leaves the keep list intact",
                 after == kept, "kept %r, now %r" % (kept, after))
            case("a conf_write read failure is logged",
                 "cannot read" in new, "new logger lines: %r" % (new,))
            case("a conf_write read failure answers non-zero",
                 r.returncode != 0,
                 "exit %d, stderr %r" % (r.returncode, r.stderr[-200:]))
# 22. a runtime copy that cannot exec is left in place whenever the version
        # record already matches: the replace gate is `[ ! -x $runtime ]` or a
        # version difference, and `-x` checks a permission bit, so a truncated
        # or wrong-architecture copy survived an upgrade while the launcher
        # preferred it unconditionally - postinst reported installed and procd
        # respawned a broken binary forever. A copy carrying the x bit that
        # cannot answer `version` stands in for both shapes (a truncated binary
        # and a wrong-architecture one both fail the exec).
        d = fresh_pkg("pkg-data-unrunnable")
        os.makedirs(os.path.join(d, "bin"), exist_ok=True)
        write(runtime_of(d),
              "#!/bin/sh\n# stands in for a copy the platform cannot run\nexit 1\n",
              0o755)
        # The version record already names the package: that is the gate the
        # defect hides behind, and the case has to prove the copy is replaced
        # despite a matching record rather than because of a missing one.
        write(version_file, "@VERSION@\n", 0o644)
        before = (len(open(logger_file).read())
                  if os.path.exists(logger_file) else 0)
        r = run_pkg(postinst_text, [], d)
        logged = (open(logger_file).read()
                  if os.path.exists(logger_file) else "")
        new = logged[before:]
        case("an unrunnable runtime copy is replaced",
             r.returncode == 0 and text_of(runtime_of(d)) == pkg_bin_stub,
             "exit %d, runtime: %r" % (r.returncode, text_of(runtime_of(d))))
        case("an unrunnable runtime copy is replaced with a log line",
             "cannot run" in new, "new logger lines: %r" % (new,))
        # The record still names the package afterwards, so the next upgrade
        # compares like any other install.
        case("the replaced copy records the package version",
             (text_of(version_file) or "").strip() == "@VERSION@",
             "recorded: %r" % (text_of(version_file),))

    # 17. the marker the once-per-boot warning uses lives in /var/run, which
        # is tmpfs: the comment above the function claimed /etc/9router-go,
        # "so a fixed box never warns again and a box whose cron was later
        # removed does", and the two disagree about the shipped
        # behaviour. /var/run is the contract — a marker on flash would be
        # a write on every boot for a warning nobody needs repeated — and
        # it means each boot warns once, not once ever.
        cron_state(False)
        for path in (marker,):
            if os.path.exists(path):
                os.remove(path)
        out_a = start(0, "20130", healthcheck='1').stdout or ""
        warned_once = os.path.exists(marker)
        case("an absent cron warns on the first boot",
             "no cron is running" in out_a and warned_once,
             "out: %r, marker: %r" % (out_a, warned_once))
        out_b = start(0, "20130", healthcheck='1').stdout or ""
        case("an absent cron stays quiet inside the same boot",
             "no cron is running" not in out_b, "out: %r" % (out_b,))
        # A reboot clears /var/run. The warning comes back with it: that
        # is the shipped once-per-boot contract the comment now states.
        for path in (marker,):
            if os.path.exists(path):
                os.remove(path)
        out_c = start(0, "20130", healthcheck='1').stdout or ""
        case("each fresh boot warns once while cron stays absent",
             "no cron is running" in out_c, "out: %r" % (out_c,))
        case("the warning marker lives in /var/run and not on flash",
             marker == os.path.join(varun_dir, "9router-go-cron-absent-warned"),
             "marker path: %r" % (marker,))
        cron_state(True)
        for path in (marker,):
            if os.path.exists(path):
                os.remove(path)

# 23. every opkg upgrade re-enables a deliberately disabled service:
        # postinst calls enable unconditionally and prerm exits early on the
        # upgrade argument, so an operator who ran disable had the rc.d links
        # recreated by every upgrade and the service returned at the next boot.
        # opkg passes the previous version as the second argument, which is the
        # only handle the package has on the two cases.
        d = fresh_pkg("pkg-data-upgrade-enable")
        run_pkg(postinst_text, [], d)
        calls_install = text_of(pkg_calls) or ""
        open(pkg_calls, "w").close()
        r = run_pkg(postinst_text, ["configure", "1.9.13"], d)
        calls_upgrade = text_of(pkg_calls) or ""
        case("a fresh install still enables the service",
             "enable" in calls_install, "calls: %r" % (calls_install,))
        case("an upgrade does not re-enable a disabled service",
             "enable" not in calls_upgrade, "calls: %r" % (calls_upgrade,))
        case("an upgrade still starts the service",
             "start" in calls_upgrade, "calls: %r" % (calls_upgrade,))
        case("an upgrade does not abort", r.returncode == 0,
             "exit %d, stderr %r" % (r.returncode, r.stderr[-200:]))
# 24. prerm deletes the runtime copy without waiting for the process to
        # die: it asks the init script to stop and removes bin/9router-go a
        # few lines later, and opkg may already have removed the init script,
        # in which case both calls fail silently and the rm runs against a
        # process still exec-ing that inode - an orphan holding the port. The
        # case runs prerm against a live process that dies two seconds in and
        # records its own death, so "waited" is observable in the log rather
        # than inferred.
        d = fresh_pkg("pkg-data-prerm-wait")
        run_pkg(postinst_text, [], d)
        death = os.path.join(tmp, "prerm-death.log")
        open(death, "w").close()
        proc = subprocess.Popen(
            ["sh", "-c", "sleep 2; printf 'dead\\n' >> " + sh_path(death)])
        # prerm's retarget maps /var/run at the harness's own run dir.
        prerm_pidfile = os.path.join(varun_dir, "9router-go.pid")
        write(prerm_pidfile, "%d\n" % proc.pid, 0o644)
        open(pkg_calls, "w").close()
        t0 = time.time()
        r = run_pkg(prerm_text, [], d)
        waited = time.time() - t0
        proc.wait()
        case("prerm waits for the process to die before removing the runtime copy",
             not os.path.exists(runtime_of(d))
             and "dead" in open(death).read() and waited >= 1.0,
             "runtime exists=%r, death log %r, waited %.1fs"
             % (os.path.exists(runtime_of(d)), open(death).read(), waited))
        # No pid file, nothing to wait for: the removal still succeeds at once.
        d = fresh_pkg("pkg-data-prerm-nowait")
        run_pkg(postinst_text, [], d)
        if os.path.exists(prerm_pidfile):
            os.remove(prerm_pidfile)
        t0 = time.time()
        r = run_pkg(prerm_text, [], d)
        case("a prerm with no pid file removes the copy without waiting",
             not os.path.exists(runtime_of(d))
             and time.time() - t0 < 1.0 and r.returncode == 0,
             "runtime exists=%r, elapsed %.1fs, exit %d"
             % (os.path.exists(runtime_of(d)), time.time() - t0, r.returncode))
        # 25. 9router-go.wrapper and 9router-go.keep.d carried zero assertions:
        # the launcher's selection order (a writable runtime copy wins over the
        # package binary, a non-executable one falls through), the DATA_DIR
        # fallback, the pidfile write, and the keep list itself. A regression in
        # any of them - exec'ing the package binary first, or -f instead of -x -
        # shipped with a green harness. exec is stubbed by recording argv, so the
        # process that answers is the one the wrapper selected.
        wr_dir = os.path.join(tmp, "wrapper")
        wr_data = os.path.join(wr_dir, "data")
        wr_bin = os.path.join(wr_data, "bin")
        wr_pkgbin = os.path.join(wr_dir, "pkg-9router-go")
        wr_pidfile = os.path.join(wr_dir, "9router-go.pid")
        exec_log = os.path.join(wr_dir, "exec.log")
        os.makedirs(wr_bin, exist_ok=True)
        write(wr_pkgbin, "#!/bin/sh\ntrue\n", 0o755)
        write(exec_log, "", 0o644)
        wrapper_text = open(os.path.join(src, "9router-go.wrapper")).read()
        wrapper_text = wrapper_text.replace(
            "PKG_BIN=/usr/libexec/9router-go/9router-go",
            "PKG_BIN=%s" % sh_path(wr_pkgbin))
        wrapper_text = wrapper_text.replace('exec "$runtime" "$@"',
                                            'exec_record "$runtime" "$@"')
        wrapper_text = wrapper_text.replace('exec "$PKG_BIN" "$@"',
                                            'exec_record "$PKG_BIN" "$@"')
        # Real uci writes the failed lookup to stderr ("uci: Entry not found"),
        # and a launcher that reads the option without 2>/dev/null carries that
        # line into logd as a service error on every CLI call. The shared stub
        # answers a failed get in silence, which would let that read look
        # clean, so this section runs the launcher against a stub that restores
        # the diagnostic: it delegates the lookup to the shared stub and adds
        # the stderr line real uci prints when the lookup fails.
        wr_uci = os.path.join(wr_dir, "uci-noisy")
        # One %s in the format string, the stub path: the %s of the launcher's
        # own printf must go through literally.
        write(wr_uci,
              "#!/bin/sh\n"
              "out=\"$('%s' \"$@\")\" || { printf 'uci: Entry not found\\n' >&2; exit 1; }\n"
              "[ -n \"$out\" ] && printf '%%s\\n' \"$out\"\n"
              "exit 0\n" % sh_path(uci), 0o755)
        wrapper_path = os.path.join(wr_dir, "9router-go.wrapper")
        # retarget rewrites the launcher's `uci`/`wget` call sites at the stubs
        # by path, so the swap above only lands once retarget has run: point
        # the launcher's uci at the noisy stub before the file is written.
        wrapper_text = retarget(wrapper_text)
        wrapper_text = wrapper_text.replace(sh_path(uci), sh_path(wr_uci))
        # The stub execs the selected binary rather than exiting: a real exec
        # replaces the shell, so the launcher's EXIT trap — pid-file cleanup
        # after a failed exec — never fires on the hand-off. An `exit 0` here
        # would fire the trap and delete the pid file the next case asserts.
        write(wrapper_path,
              "#!/bin/sh\n"
              "exec_record() {\n"
              '    wr_bin="$1"; shift\n'
              "    printf '%s|%s|%s\\n' \"$wr_bin\" \"$DATA_DIR\" \"$*\" >> "
              + sh_path(exec_log) + "\n"
              "    exec \"$wr_bin\" \"$@\"\n"
              "}\n"
              + wrapper_text, 0o755)

        def wr_run(extra_env):
            open(exec_log, "w").close()
            wr_env = dict(env)
            wr_env.update(extra_env)
            return run([sh, wrapper_path, "version"], wr_env, cwd=wr_dir)

        def wr_exec():
            return (open(exec_log).read().strip().split("|")
                    if os.path.exists(exec_log) and open(exec_log).read().strip()
                    else ["", "", ""])

        # The writable copy is what `9router-go update` rewrites and what the
        # procd service starts, so the launcher has to prefer it.
        write(os.path.join(wr_bin, "9router-go"), "#!/bin/sh\ntrue\n", 0o755)
        wr_run({"DATA_DIR": wr_data, "NINE_ROUTER_PIDFILE": wr_pidfile})
        case("a writable runtime copy is exec'd, not the package binary",
             wr_exec()[0] == os.path.join(wr_bin, "9router-go")
             and wr_exec()[1] == wr_data and wr_exec()[2] == "version",
             "exec: %r" % (wr_exec(),))
        case("the launcher writes the pidfile the init script names",
             os.path.exists(wr_pidfile)
             and open(wr_pidfile).read().strip().isdigit(),
             "pidfile: %r" % (open(wr_pidfile).read().strip()
                              if os.path.exists(wr_pidfile) else None,))
        # A runtime copy that lost its exec bit is an update gone wrong, not a
        # reason to leave the gateway down: the launcher falls through to the
        # package binary.
        os.chmod(os.path.join(wr_bin, "9router-go"), 0o644)
        wr_run({"DATA_DIR": wr_data})
        case("a non-executable runtime copy falls through to the package binary",
             wr_exec()[0] == wr_pkgbin,
             "exec: %r" % (wr_exec(),))
        # DATA_DIR answers /opt/9router when the option is absent: the empty uci
        # database is the absent option, which is the only way to reach the
        # fallback with the stub uci present. Against the stub that prints what
        # real uci prints, that same run also proves the launcher does not leak
        # uci's "Entry not found" line into stderr on a box with no config.
        empty_db = os.path.join(wr_dir, "empty-uci.db")
        open(exec_log, "w").close()
        wr_env = dict(env)
        wr_env.pop("DATA_DIR", None)
        wr_env["UCI_DB"] = sh_path(empty_db)
        r = run([sh, wrapper_path, "version"], wr_env, cwd=wr_dir)
        case("an absent data_dir falls back to /opt/9router",
             wr_exec()[0] == wr_pkgbin and wr_exec()[1] == "/opt/9router",
             "exec: %r" % (wr_exec(),))
        case("a launcher run with no config leaves stderr clean",
             r.stderr.strip() == "",
             "stderr: %r" % (r.stderr[-200:],))
        # The pidfile write exists for the init script's service run: a CLI
        # invocation with the variable unset must not create one.
        if os.path.exists(wr_pidfile):
            os.remove(wr_pidfile)
        wr_run({"DATA_DIR": wr_data, "NINE_ROUTER_PIDFILE": ""})
        case("a CLI run writes no pidfile when the init script named none",
             not os.path.exists(wr_pidfile),
             "pidfile exists: %r" % (os.path.exists(wr_pidfile),))
        # 25c. A failed exec leaves the pid file naming a process that never
        # became the gateway: the launcher writes the pid file and then execs,
        # and when the exec fails — a truncated or wrong-architecture runtime
        # copy, the failure postinst's own gate catches — the shell exits with
        # the pid file behind it, and every liveness reader (the init's
        # status, the LuCI badge, the backup helper) answers kill -0 on it as
        # running. The wrapper now sets an EXIT trap after the pid-file write
        # that removes the file only while it still names this pid; a
        # successful exec replaces the shell and the trap never fires, so the
        # failed exec is the only path that cleans up. Whether the trap runs
        # when exec fails is shell semantics: busybox ash — the shell OpenWrt
        # runs the launcher under — runs it, bash does not, so the case probes
        # the available shells with the semantics under test and runs the real
        # wrapper under the first that fires, saying SKIP where none does.
        wr591_pidfile = os.path.join(wr_dir, "execfail.pid")
        wr591_data = os.path.join(wr_dir, "execfail-data")
        wr591_bin = os.path.join(wr591_data, "bin")
        os.makedirs(wr591_bin, exist_ok=True)
        wr591_pkgbin = os.path.join(wr_dir, "execfail-pkgbin")
        wr591_text = open(os.path.join(src, "9router-go.wrapper")).read()
        wr591_text = wr591_text.replace(
            "PKG_BIN=/usr/libexec/9router-go/9router-go",
            "PKG_BIN=%s" % sh_path(wr591_pkgbin))
        wr591_path = os.path.join(wr_dir, "execfail.wrapper")
        write(wr591_path, wr591_text, 0o755)

        def wr591_probe():
            # A probe writes a pid file, sets the same guarded EXIT trap the
            # launcher sets, and execs a binary that does not exist. The
            # shell that leaves the pid file removed is the one the
            # launcher's trap can be observed under.
            probe = os.path.join(wr_dir, "execfail-probe.sh")
            write(probe,
                  "trap '[ \"$(cat %s 2>/dev/null)\" = \"$$\" ] && rm -f %s' EXIT\n"
                  "printf '%%s\\n' \"$$\" > %s\n"
                  "exec /nonexistent-execfail-probe\n"
                  % (sh_path(wr591_pidfile), sh_path(wr591_pidfile),
                     sh_path(wr591_pidfile)), 0o755)
            cands = []
            bb = shutil.which("busybox")
            if bb:
                cands.append([bb, "sh"])
            cands.append([sh])
            dash = shutil.which("dash")
            if dash and os.path.realpath(dash) != os.path.realpath(sh):
                cands.append([dash])
            for cand in cands:
                if os.path.exists(wr591_pidfile):
                    os.remove(wr591_pidfile)
                run(cand + [probe], env, cwd=wr_dir)
                if not os.path.exists(wr591_pidfile):
                    return cand
            return None

        wr591_shell = wr591_probe()
        if wr591_shell is None:
            print("SKIP: no available shell runs its EXIT trap on a failed "
                  "exec (wrapper exec-failure cleanup cases)")
        else:
            # The runtime copy exists but lost its exec bit — the shape an
            # update gone wrong leaves — so the launcher falls through to the
            # package binary, and this pkgbin does not exist: the exec the
            # wrapper ends in is the one that fails.
            write(os.path.join(wr591_bin, "9router-go"),
                  "#!/bin/sh\nexit 0\n", 0o644)
            wr591_env = dict(env)
            wr591_env["DATA_DIR"] = sh_path(wr591_data)
            wr591_env["NINE_ROUTER_PIDFILE"] = sh_path(wr591_pidfile)
            if os.path.exists(wr591_pidfile):
                os.remove(wr591_pidfile)
            r = run(wr591_shell + [wr591_path, "version"], wr591_env,
                    cwd=wr_dir)
            case("a failed exec removes the pid file it wrote",
                 r.returncode != 0 and not os.path.exists(wr591_pidfile),
                 "exit %d, pidfile %r, stderr %r" % (
                     r.returncode, text_of(wr591_pidfile), r.stderr[-200:]))
            # The successful exec path is the guard: the trap must not fire
            # when the shell is replaced, or a running gateway would lose its
            # pid file. The runtime copy regains its exec bit.
            os.chmod(os.path.join(wr591_bin, "9router-go"), 0o755)
            r = run(wr591_shell + [wr591_path, "version"], wr591_env,
                    cwd=wr_dir)
            case("a successful exec keeps the pid file the launcher wrote",
                 r.returncode == 0 and os.path.exists(wr591_pidfile)
                 and (text_of(wr591_pidfile) or "").strip().isdigit(),
                 "exit %d, pidfile %r" % (
                     r.returncode, text_of(wr591_pidfile)))
        # The keep list is the other half: /etc/9router-go itself and
        # /opt/9router/bin are deliberately not in it, and the four paths that
        # are have to be exactly those.
        keepd = open(os.path.join(src, "9router-go.keep.d")).read()
        keep_paths = [l.strip() for l in keepd.splitlines()
                      if l.strip() and not l.lstrip().startswith("#")]
        case("the keep list names the state paths and neither the binary nor the backup dir",
             keep_paths == ["/etc/9router-go/runtime-version",
                            "/etc/9router-go/sysupgrade-data-dir",
                            "/opt/9router/db", "/opt/9router/uploads"],
             "keep list: %r" % (keep_paths,))
        # An ACL file grant is a promise about a path the session touches: a
        # read grant on a path no shipped Lua reads is a read grant a local
        # user can abuse, because rpcd opens whatever the ACL names.
        acl = json.loads(open(os.path.join(src, "luci-app-9router-go/acl.json")).read())
        app = acl["luci-app-9router-go"]
        grants = sorted(set(app["read"]["file"]) | set(app["write"]["file"]))
        touched = set()
        for name in ("luci-app-9router-go/luasrc/controller/9router-go.lua",
                     "luci-app-9router-go/luasrc/view/9router-go/overview.htm"):
            for line in open(os.path.join(src, name)).read().splitlines():
                if re.search(r"fs\.readfile|io\.popen|os\.execute", line):
                    for literal in re.findall(r'"(/[^"]*)"', line):
                        token = literal.split()[0] if literal.split() else ""
                        if token.startswith("/"):
                            touched.add(token)
        unbacked = [p for p in grants if p not in touched]
        case("every ACL file grant is a path the shipped controller or overview touches",
             not unbacked,
             "grants no shipped file touches: %r (touched: %r)"
             % (unbacked, sorted(touched)))
        # 25a. the two GitHub Copilot profile overrides reach procd as
        # GITHUB_COPILOT_CLI_VERSION / GITHUB_COPILOT_MACHINE_ID. The gateway
        # reads both from its environment (github_copilot_profile.go): the
        # version is the "copilot/<version>" user agent it sends toward the
        # Copilot endpoints and the machine id the x-client-machine-id
        # header the real CLI sends as one stable device id. The gateway
        # bounds only the version itself (safeCopilotVersionPattern) and
        # reads the machine id verbatim, so the guard in the init script is
        # the only thing that decides what lands in an outbound request
        # header. Both default to empty and export nothing.
        # Self-contained recorder, the same shape as the mirror block
        # above.
        copilot_vars = (
            ("github_copilot_cli_version", "GITHUB_COPILOT_CLI_VERSION"),
            ("github_copilot_machine_id", "GITHUB_COPILOT_MACHINE_ID"),
        )
        copilot_good = {
            "github_copilot_cli_version": ("1.0.104", "1.0.0-rc.1", "0.25.4"),
            "github_copilot_machine_id": (
                "e4a1c2b0-9d3f-4c8a-b7e6-1f2a3b4c5d6e",
                "00000000-0000-4000-8000-000000000000"),
        }
        copilot_bad = {
            "github_copilot_cli_version": (
                "-1.0.104", ".1.0.104", "1/0.104", "1.0.104 ",
                "a" * 33),
            "github_copilot_machine_id": (
                "not-a-uuid", "e4a1c2b09d3f4c8ab7e61f2a3b4c5d6e",
                "e4a1c2b0-9d3f-4c8a-b7e6-1f2a3b4c5d6eX",
                "e4a1c2b0-9d3f-4c8a-b7e6-1f2a3b4c5d6g"),
        }

        def start_copilot(option, value):
            captured = os.path.join(tmp, "procd_copilot.log")
            open(captured, "w").close()
            injected = (
                "CFG_enabled=1\n"
                "CFG_port=20130\n"
                "CFG_host=''\n"
                "CFG_data_dir=" + sh_path(data_dir) + "\n"
                "CFG_auto_update=0\n"
                "CFG_jwt_secret=''\n"
                "CFG_log_level=info\n"
                "CFG_healthcheck=0\n"
                "CFG_open_lan=0\n"
                "CFG_" + option + "=" + shquote(value) + "\n"
            )
            recorder = ("procd_set_param() { printf '%s\\n' \"$*\" >> \""
                        + sh_path(captured) + "\"; }\n")
            path = os.path.join(tmp, "start_copilot.sh")
            write(path, prelude + recorder + injected + retarget(body)
                  + "\nstart_service\n")
            r = run([sh, path], env, cwd=tmp)
            r.procd = open(captured).read()
            return r

        for option, env_name in copilot_vars:
            for good in copilot_good[option]:
                r = start_copilot(option, good)
                case("%s %s becomes %s" % (option, good, env_name),
                     ("env %s=%s" % (env_name, good)) in r.procd,
                     "procd params: %r" % (r.procd,))
                case("%s %s does not abort start" % (option, good),
                     r.returncode == 0 and r.stderr.strip() == "",
                     "exit %d, stderr %r" % (r.returncode, r.stderr[-200:]))
            # Empty is the default and keeps the gateway's own packaged
            # version and its per-process device id, so nothing is
            # exported - an empty variable would be read as set.
            r = start_copilot(option, "")
            case("an empty %s exports nothing" % option,
                 env_name not in r.procd and r.returncode == 0,
                 "procd params: %r" % (r.procd,))
            for bad in copilot_bad[option]:
                open(logger_file, "w").close()
                r = start_copilot(option, bad)
                case("%s %r exports nothing"
                     % (option, bad[:40] + ("..." if len(bad) > 40 else "")),
                     env_name not in r.procd,
                     "procd params: %r" % (r.procd,))
                case("%s %r is logged and does not abort start"
                     % (option, bad[:40] + ("..." if len(bad) > 40 else "")),
                     r.returncode == 0 and r.stderr.strip() == ""
                     and ("%s" % option) in open(logger_file).read()
                     and "exporting nothing" in open(logger_file).read(),
                     "exit %d, stderr %r, logger %r"
                     % (r.returncode, r.stderr[-200:],
                        open(logger_file).read()[-200:]))
        # 26. the opencode executor's two stealth switches reach procd as
        # OPENCODE_PLAIN_HTTP / OPENCODE_V2_REFERENCE_FINGERPRINT, and only
        # when the operator asks for them. The gateway reads each with
        # `os.Getenv(...) == "1"` (opencode_stealth.go), so the export is
        # the literal 1 and the default is off: no export leaves the
        # executor's reference transport in place. Recorder is start_plain
        # above — the same shape the web stealth flags already use.
        opencode_vars = (
            ("opencode_plain_http", "OPENCODE_PLAIN_HTTP"),
            ("opencode_v2_reference_fingerprint",
             "OPENCODE_V2_REFERENCE_FINGERPRINT"),
        )
        for option, env_name in opencode_vars:
            r = start_plain(option, "1")
            case("%s 1 becomes %s=1" % (option, env_name),
                 ("env %s=1" % env_name) in r.procd,
                 "procd params: %r" % (r.procd,))
            case("%s 1 does not abort start" % option,
                 r.returncode == 0 and r.stderr.strip() == "",
                 "exit %d, stderr %r" % (r.returncode, r.stderr[-200:]))
            # The default and every other spelling export nothing: the gateway
            # compares against the exact "1", so anything else leaves the
            # stealth transport alone. The read is an arithmetic compare, so
            # this is the same guard every boolean option in the file carries:
            # a present-but-empty option is a value, not an absent one, and
            # an empty operand is an error in ash ("bad number") that takes
            # the branch on the error status instead of on a value.
            for flag in ("0", "", "true", "yes", "on", "1 "):
                r = start_plain(option, flag)
                case("%s %r exports nothing" % (option, flag),
                     env_name not in r.procd,
                     "procd params: %r" % (r.procd,))
                case("%s %r leaves stderr clean" % (option, flag),
                     r.returncode == 0 and r.stderr.strip() == "",
                     "exit %d, stderr %r" % (r.returncode, r.stderr[-200:]))
        # 25b. the retired master key reaches procd as
        # ROUTER_MASTER_KEY_PREVIOUS, and only when it holds a key the vault
        # would accept. The gateway's envelope encryption reads the variable
        # as a base64 32-byte key (internal/vault/vault.go:
        # masterKeyFromEnv, KeySize) and accepts a DEK wrapped under either
        # key, so moving the new key back into ROUTER_MASTER_KEY and the old
        # one back here is the whole rollback. Empty — the default — exports
        # nothing: without the retired key a rotation still works, it just
        # stops being revertible until the operator restores the old value.
        # The guard is the key's own shape — 44 characters, the base64
        # alphabet plus one trailing '=' pad — so a pasted value that decodes
        # to the wrong byte count is refused with a log line instead of
        # exported as a variable the gateway would only warn about.
        # Self-contained recorder, the same shape as the blocks above.
        prev_key = "AAECAwQFBgcICQoLDA0ODxAREhMUFRYXGBkaGxwdHh8="
        prev_bad = (
            ("43 chars, no pad", prev_key[:-1]),
            ("45 chars, one pad too many", prev_key + "="),
            ("the pad sits mid-string", prev_key[:10] + "=" + prev_key[11:]),
            ("41 chars", prev_key[:40] + "="),
            ("a byte outside the alphabet", prev_key[:-1] + "!"),
            ("leading whitespace", " " + prev_key),
        )

        def start_previous_key(value):
            captured = os.path.join(tmp, "procd_prevkey.log")
            open(captured, "w").close()
            injected = (
                "CFG_enabled=1\n"
                "CFG_port=20130\n"
                "CFG_host=''\n"
                "CFG_data_dir=" + sh_path(data_dir) + "\n"
                "CFG_auto_update=0\n"
                "CFG_jwt_secret=''\n"
                "CFG_log_level=info\n"
                "CFG_healthcheck=0\n"
                "CFG_open_lan=0\n"
                "CFG_router_master_key_previous=" + shquote(value) + "\n"
            )
            recorder = ("procd_set_param() { printf '%s\\n' \"$*\" >> \""
                        + sh_path(captured) + "\"; }\n")
            path = os.path.join(tmp, "start_prevkey.sh")
            write(path, prelude + recorder + injected + retarget(body)
                  + "\nstart_service\n")
            r = run([sh, path], env, cwd=tmp)
            r.procd = open(captured).read()
            return r

        r = start_previous_key(prev_key)
        case("a base64 32-byte router_master_key_previous becomes ROUTER_MASTER_KEY_PREVIOUS",
             "env ROUTER_MASTER_KEY_PREVIOUS=" in r.procd,
             "procd params: %r" % (r.procd,))
        case("a well-formed router_master_key_previous does not abort start",
             r.returncode == 0 and r.stderr.strip() == "",
             "exit %d, stderr %r" % (r.returncode, r.stderr[-200:]))
        r = start_previous_key("")
        case("empty router_master_key_previous exports nothing",
             "ROUTER_MASTER_KEY_PREVIOUS" not in r.procd,
             "procd params: %r" % (r.procd,))
        case("empty router_master_key_previous does not abort start",
             r.returncode == 0 and r.stderr.strip() == "",
             "exit %d, stderr %r" % (r.returncode, r.stderr[-200:]))
        for label, bad in prev_bad:
            open(logger_file, "w").close()
            r = start_previous_key(bad)
            case("router_master_key_previous %s exports nothing" % (label,),
                 "ROUTER_MASTER_KEY_PREVIOUS" not in r.procd,
                 "procd params: %r" % (r.procd,))
            case("router_master_key_previous %s is logged and does not abort start" % (label,),
                 r.returncode == 0 and r.stderr.strip() == ""
                 and "router_master_key_previous" in open(logger_file).read()
                 and "exporting nothing" in open(logger_file).read(),
                 "exit %d, stderr %r, logger %r"
                 % (r.returncode, r.stderr[-200:],
                    open(logger_file).read()[-200:]))

        # 25b. the extra CA bundle reaches procd as NODE_EXTRA_CA_CERTS.
        # The gateway reads the variable as a plain present/absent switch
        # (proxy/gzip_request.go, freebuff_identity.go): non-empty means an
        # extra CA bundle is on disk, and the value is the bundle's own
        # path. An image with a private-CA upstream is the case that needs
        # it, and on OpenWrt there is no .env and no environment file, so
        # this UCI option is the only way to name the bundle. The value is
        # bound the way log_file is: an absolute path under the configured
        # data_dir or /etc, plus a length bound that keeps a paste out of an
        # environment variable. Empty (the packaged default) exports
        # nothing, which is the state an unset variable already means to
        # the gateway.
        ca_good = ("/etc/9router-go/extra-ca.pem",
                   "/etc/ssl/certs/my-ca.crt",
                   data_dir + "/extra-ca.pem")
        # /opt/9router is the DEFAULT data_dir, not this run's: the
        # recorder injects the harness's own data_dir, so a bundle under
        # the default directory is refused here exactly as a router with a
        # custom data_dir refuses it.
        ca_bad = ("extra-ca.pem", "./extra-ca.pem", "/tmp/extra-ca.pem",
                  "/opt/9router/extra-ca.pem", "/etcssl/extra-ca.pem")
        ca_long = "/etc/" + ("a" * 252)
        ca_logger = os.path.join(tmp, "ca_logger.log")

        def start_ca(option, value):
            captured = os.path.join(tmp, "procd_ca.log")
            open(captured, "w").close()
            injected = (
                "CFG_enabled=1\n"
                "CFG_port=20130\n"
                "CFG_host=''\n"
                "CFG_data_dir=" + sh_path(data_dir) + "\n"
                "CFG_auto_update=0\n"
                "CFG_jwt_secret=''\n"
                "CFG_log_level=info\n"
                "CFG_healthcheck=0\n"
                "CFG_open_lan=0\n"
                "CFG_" + option + "=" + shquote(value) + "\n"
            )
            recorder = ("procd_set_param() { printf '%s\\n' \"$*\" >> \""
                        + sh_path(captured) + "\"; }\n")
            path = os.path.join(tmp, "start_ca.sh")
            write(path, prelude + recorder + injected + retarget(body)
                  + "\nstart_service\n")
            # A private LOGGER_FILE: the refusal cases below drive values
            # the guard logs, and those lines must not land in the shared
            # log — the log_file case counts every "not an absolute path"
            # line the whole run wrote, and a refused CA path is logged
            # the same kind of line.
            ca_env = dict(env)
            ca_env["LOGGER_FILE"] = ca_logger
            open(ca_logger, "w").close()
            r = run([sh, path], ca_env, cwd=tmp)
            r.procd = open(captured).read()
            return r

        r = start_ca("extra_ca_certs", "")
        case("extra_ca_certs '' exports nothing",
             "NODE_EXTRA_CA_CERTS" not in r.procd,
             "procd params: %r" % (r.procd,))
        case("extra_ca_certs '' does not abort start",
             r.returncode == 0 and r.stderr.strip() == "",
             "exit %d, stderr %r" % (r.returncode, r.stderr[-200:]))
        for good in ca_good:
            r = start_ca("extra_ca_certs", good)
            case("extra_ca_certs %s becomes NODE_EXTRA_CA_CERTS" % good,
                 ("env NODE_EXTRA_CA_CERTS=%s" % good) in r.procd,
                 "procd params: %r" % (r.procd,))
            case("extra_ca_certs %s does not abort start" % good,
                 r.returncode == 0 and r.stderr.strip() == "",
                 "exit %d, stderr %r" % (r.returncode, r.stderr[-200:]))
        for bad in ca_bad + (ca_long,):
            short = bad[:40] + ("..." if len(bad) > 40 else "")
            r = start_ca("extra_ca_certs", bad)
            case("extra_ca_certs %r exports nothing" % short,
                 "NODE_EXTRA_CA_CERTS" not in r.procd,
                 "procd params: %r" % (r.procd,))
            case("extra_ca_certs %r is logged and does not abort start" % short,
                 r.returncode == 0 and r.stderr.strip() == ""
                 and "extra_ca_certs" in open(ca_logger).read()
                 and "exporting nothing" in open(ca_logger).read(),
                 "exit %d, stderr %r, logger %r"
                 % (r.returncode, r.stderr[-200:],
                    open(ca_logger).read()[-200:]))
        # 26a. the vault's key-encryption key reaches procd as
        # ROUTER_MASTER_KEY, and only in the one shape the vault decodes:
        # the base64 of exactly 32 bytes (vault.go: MasterKeyEnv, KeySize).
        # The gateway never mints the key itself — an absent variable leaves
        # the vault disabled and provider credentials in plaintext
        # (NewFromEnv), and a key that is lost makes every sealed credential
        # unrecoverable — so postinst fills it once and the init exports it
        # only when it is that key: 44 base64 characters decoding to 32
        # bytes, within a 256-byte bound. A value of any other byte count,
        # any other byte, or a pasted blob is refused with a log line
        # instead of exported as a key the vault reads as unusable.
        # Self-contained recorder, the same shape as the blocks above.
        def start_master_key(value):
            captured = os.path.join(tmp, "procd_master_key.log")
            open(captured, "w").close()
            injected = (
                "CFG_enabled=1\n"
                "CFG_port=20130\n"
                "CFG_host=''\n"
                "CFG_data_dir=" + sh_path(data_dir) + "\n"
                "CFG_auto_update=0\n"
                "CFG_jwt_secret=''\n"
                "CFG_log_level=info\n"
                "CFG_healthcheck=0\n"
                "CFG_open_lan=0\n"
                "CFG_router_master_key=" + shquote(value) + "\n"
            )
            recorder = ("procd_set_param() { printf '%s\\n' \"$*\" >> \""
                        + sh_path(captured) + "\"; }\n")
            path = os.path.join(tmp, "start_master_key.sh")
            write(path, prelude + recorder + injected + retarget(body)
                  + "\nstart_service\n")
            r = run([sh, path], env, cwd=tmp)
            r.procd = open(captured).read()
            return r

        for good, label in (
                ("MDEyMzQ1Njc4OWFiY2RlZjAxMjM0NTY3ODlhYmNkZWY=", "a 32-byte key"),
                ("A" * 43 + "=", "the shortest 32-byte key")):
            r = start_master_key(good)
            case("%s becomes ROUTER_MASTER_KEY verbatim" % label,
                 ("env ROUTER_MASTER_KEY=" + good) in r.procd,
                 "procd params: %r" % (r.procd,))
            case("%s does not abort start" % label,
                 r.returncode == 0 and r.stderr.strip() == "",
                 "exit %d, stderr %r" % (r.returncode, r.stderr[-200:]))
        r = start_master_key("")
        case("empty router_master_key exports nothing",
             "ROUTER_MASTER_KEY" not in r.procd,
             "procd params: %r" % (r.procd,))
        case("empty router_master_key does not abort start",
             r.returncode == 0 and r.stderr.strip() == "",
             "exit %d, stderr %r" % (r.returncode, r.stderr[-200:]))
        for bad in ("MDEyMzQ1Njc4OWFiY2RlZg==",          # 24 chars: a 16-byte key
                    "A" * 88 + "=",                      # 89 chars: a 64-byte key
                    "AAAAAAAAAAAAAAAAAAAAAAAAAAA=AAAAAAAAAAAAAAAAAAAA==",
                                                         # 44 chars, '=' inside: not base64 of 32 bytes
                    "A" * 44,                            # no padding: does not decode
                    "!" + "A" * 43,                      # a byte outside base64
                    "A" * 300):                          # pasted blob: past the bound
            r = start_master_key(bad)
            case("router_master_key %r exports nothing" % bad[:24],
                 "ROUTER_MASTER_KEY" not in r.procd,
                 "procd params: %r" % (r.procd,))
            case("router_master_key %r does not abort start" % bad[:24],
                 r.returncode == 0 and r.stderr.strip() == "",
                 "exit %d, stderr %r" % (r.returncode, r.stderr[-200:]))
        # 27. The two desktop-app paths the gateway reads from the
        # environment. mcodelease's ResolveDataDir reads
        # MINIMAX_DESKTOP_DATA_DIR to find the desktop install a lease
        # connection borrows from, and the dashboard's AutoClaw credits
        # handler reads AUTOCLAW_SNAPSHOT to find the snapshot it serves;
        # each keeps its own default while the variable is unset, so
        # empty - the packaged default - must export nothing rather than
        # a set-but-empty variable. On OpenWrt, with no .env and no
        # environment file, these two UCI options are the only way to
        # name either path. Self-contained recorder, the same shape as
        # the Azure block.
        desktop_strings = (
            ("minimax_desktop_data_dir", "MINIMAX_DESKTOP_DATA_DIR"),
            ("autoclaw_snapshot", "AUTOCLAW_SNAPSHOT"),
        )

        def start_desktop(option, value):
            captured = os.path.join(tmp, "procd_desktop.log")
            open(captured, "w").close()
            injected = (
                "CFG_enabled=1\n"
                "CFG_port=20130\n"
                "CFG_host=''\n"
                "CFG_data_dir=" + sh_path(data_dir) + "\n"
                "CFG_auto_update=0\n"
                "CFG_jwt_secret=''\n"
                "CFG_log_level=info\n"
                "CFG_healthcheck=0\n"
                "CFG_open_lan=0\n"
                "CFG_" + option + "=" + shquote(value) + "\n"
            )
            recorder = ("procd_set_param() { printf '%s\\n' \"$*\" >> \""
                        + sh_path(captured) + "\"; }\n")
            path = os.path.join(tmp, "start_desktop.sh")
            write(path, prelude + recorder + injected + retarget(body)
                  + "\nstart_service\n")
            r = run([sh, path], env, cwd=tmp)
            r.procd = open(captured).read()
            return r

        for option, env_name in desktop_strings:
            # Empty is the packaged default and exports nothing: a value
            # a page cleared leaves behind must read as "the gateway's
            # own default", which is what an absent variable means to it.
            r = start_desktop(option, "")
            case("%s '' exports nothing" % option,
                 env_name not in r.procd,
                 "procd params: %r" % (r.procd,))
            case("%s '' does not abort start" % option,
                 r.returncode == 0 and r.stderr.strip() == "",
                 "exit %d, stderr %r" % (r.returncode, r.stderr[-200:]))
            for good in ('/mnt/sda1/9router/desktop',
                         '/opt/9router/state/autoclaw-credits.json'):
                r = start_desktop(option, good)
                case("%s (%s) is exported" % (option, good),
                     ("env %s=%s" % (env_name, good)) in r.procd,
                     "procd params: %r" % (r.procd,))
                case("%s (%s) does not abort start" % (option, good),
                     r.returncode == 0 and r.stderr.strip() == "",
                     "exit %d, stderr %r" % (r.returncode, r.stderr[-200:]))
            # The gateway resolves each value as a path of its own: a
            # relative one is read against the process's cwd (which procd
            # leaves at /) and names nothing the operator pointed at, and
            # one past 256 bytes is a copy-paste error. Both export
            # nothing and leave the start otherwise untouched.
            for bad, label in (('mnt/sda1/9router/desktop',
                                'a relative path'),
                               ('a' * 257, 'a value past 256 bytes')):
                r = start_desktop(option, bad)
                case("%s refuses %s" % (option, label),
                     env_name not in r.procd
                     and r.returncode == 0 and r.stderr.strip() == "",
                     "procd params: %r, exit %d, stderr %r"
                     % (r.procd, r.returncode, r.stderr[-200:]))

        # 28. The docs gate for healthcheck_timeout's 60-second ceiling.
        # 9router-go-healthcheck clamps any timeout above 60 to the cron
        # interval - busybox crond runs its jobs one at a time, so a longer
        # probe can block the scheduled backup behind it - but the
        # Service-control block documented only the 0 floor: an operator who
        # set 300 saw a 5-or-60-second probe with no stated reason. The doc
        # must carry the ceiling beside the floor sentence.
        docs_path = os.path.join(os.path.dirname(src), "docs", "OPENWRT.md")
        docs_lines = (text_of(docs_path) or "").splitlines()
        row = next((i for i, line in enumerate(docs_lines)
                    if "uci get 9router-go.main.healthcheck_timeout" in line),
                   None)
        # The timeout row's own comment block: the lines from the row down to
        # the next `uci get` row, so the assertion cannot be satisfied by a
        # "60" that belongs to the backoff paragraph.
        block = []
        if row is not None:
            for line in docs_lines[row + 1:]:
                if "uci get" in line:
                    break
                block.append(line)
        block_text = "\n".join(block)
        case("the healthcheck_timeout row names the 60-second cron ceiling",
             row is not None
             and "read as the shipped 5" in block_text
             and "60" in block_text and "cron" in block_text,
             "docs/OPENWRT.md timeout block: %r" % (block_text,))

        # 9j. qoder_model_queue_max_wait_ms reaches procd as
        # QODER_MODEL_QUEUE_MAX_WAIT_MS, and only for a whole number of
        # milliseconds: the Qoder lanes hold a queued request until a model
        # slot frees (qoder_queue.go), so an operator bounds that wait with
        # it. Zero, empty and non-numeric all mean "use the gateway default"
        # and export nothing, the same contract every timeout option in this
        # file carries; a value past seven digits is a paste error refused
        # before the -gt test reads it. Self-contained recorder, the same
        # shape as the MiniMax block above.

        def start_qoder(value):
            captured = os.path.join(tmp, "procd_qoder.log")
            open(captured, "w").close()
            injected = (
                "CFG_enabled=1\n"
                "CFG_port=20130\n"
                "CFG_host=''\n"
                "CFG_data_dir=" + sh_path(data_dir) + "\n"
                "CFG_auto_update=0\n"
                "CFG_jwt_secret=''\n"
                "CFG_log_level=info\n"
                "CFG_healthcheck=0\n"
                "CFG_open_lan=0\n"
                "CFG_qoder_model_queue_max_wait_ms=" + shquote(value) + "\n"
            )
            recorder = ("procd_set_param() { printf '%s\\n' \"$*\" >> \""
                        + sh_path(captured) + "\"; }\n")
            path = os.path.join(tmp, "start_qoder.sh")
            write(path, prelude + recorder + injected + retarget(body)
                  + "\nstart_service\n")
            r = run([sh, path], dict(env), cwd=tmp)
            r.procd = open(captured).read()
            return r

        for value in ("", "0"):
            r = start_qoder(value)
            case("qoder_model_queue_max_wait_ms %r exports nothing" % value,
                 "QODER_MODEL_QUEUE_MAX_WAIT_MS" not in r.procd,
                 "procd params: %r" % (r.procd,))
            case("qoder_model_queue_max_wait_ms %r does not abort start" % value,
                 r.returncode == 0 and r.stderr.strip() == "",
                 "exit %d, stderr %r" % (r.returncode, r.stderr[-200:]))
        r = start_qoder("abc")
        case("a non-numeric qoder_model_queue_max_wait_ms exports nothing",
             "QODER_MODEL_QUEUE_MAX_WAIT_MS" not in r.procd,
             "procd params: %r" % (r.procd,))
        case("a non-numeric qoder_model_queue_max_wait_ms does not abort start",
             r.returncode == 0 and r.stderr.strip() == "",
             "exit %d, stderr %r" % (r.returncode, r.stderr[-200:]))
        r = start_qoder("45000")
        case("qoder_model_queue_max_wait_ms 45000 reaches the gateway",
             "env QODER_MODEL_QUEUE_MAX_WAIT_MS=45000" in r.procd,
             "procd params: %r" % (r.procd,))
        case("qoder_model_queue_max_wait_ms 45000 does not abort start",
             r.returncode == 0 and r.stderr.strip() == "",
             "exit %d, stderr %r" % (r.returncode, r.stderr[-200:]))
        r = start_qoder("12345678")
        case("a qoder_model_queue_max_wait_ms past seven digits exports nothing",
             "QODER_MODEL_QUEUE_MAX_WAIT_MS" not in r.procd,
             "procd params: %r" % (r.procd,))
        case("a qoder_model_queue_max_wait_ms past seven digits "
             "does not abort start",
             r.returncode == 0 and r.stderr.strip() == "",
             "exit %d, stderr %r" % (r.returncode, r.stderr[-200:]))

        # Docs gate: the pid-file paragraph. openwrt/9router-go.wrapper writes
        # the pid with `printf '%s\n' "$$"`, but the paragraph quoted
        # `echo $$` before `exec` — an implementation the script no longer
        # matches — and the line is what an operator reads to reason about
        # the pid file's ownership. The paragraph must keep naming the
        # launcher as the writer without pinning a builtin the wrapper is
        # free to change; the `procd_set_param pidfile` contrast stays.
        docs_path = os.path.join(os.path.dirname(src), "docs", "OPENWRT.md")
        docs = text_of(docs_path)
        paras = [" ".join(p.split()) for p in (docs or "").split("\n\n")
                 if "pid file" in " ".join(p.split())
                 and "procd_set_param pidfile" in " ".join(p.split())]
        if docs is None:
            detail = "docs/OPENWRT.md not found at %s" % docs_path
        elif len(paras) != 1:
            detail = ("expected exactly one pid-file paragraph in "
                      "docs/OPENWRT.md, found %d" % len(paras))
        else:
            detail = ("the pid-file paragraph still quotes a builtin: %s"
                      % paras[0][:140])
        case("the pid-file paragraph names the launcher without quoting `echo $$`",
             docs is not None and len(paras) == 1 and "echo $$" not in paras[0],
             detail)
        # 29. the docs gate: the log_level row in docs/OPENWRT.md has to
        # carry the export rule beside the log_format row that already
        # states its own — the page's four spellings are exported and
        # anything else exports nothing — so an operator who hand-sets a
        # value the page refuses reads in the docs what the service does
        # with it. Read through text_of: a missing doc must FAIL the
        # case, not end the run.
        docs_path = os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
            "docs", "OPENWRT.md")
        doc = text_of(docs_path)
        log_level_row = None
        for line in (doc or "").splitlines():
            if "uci set 9router-go.main.log_level=" in line:
                log_level_row = line
                break
        case("the docs log_level row names the export rule",
             log_level_row is not None
             and "debug/info/warn/error" in log_level_row
             and "exports nothing" in log_level_row,
             "log_level row: %r (docs %s)"
             % (log_level_row,
                "read" if doc is not None else "MISSING"))
        # 9k. The update channel's three UCI options reach procd as
        # UPDATE_REPO / UPDATE_URL / UPSTREAM_API_BASE, and only when set: the
        # gateway reads each from the environment (updater.go: UPDATE_URL with
        # the packaged version manifest as its fallback, UPDATE_REPO with
        # luqman-v1/9router-go, UPSTREAM_API_BASE with api.github.com), so
        # empty - the packaged default - exports nothing and keeps the
        # gateway's own channel. On a router there is no .env and no
        # environment file, so a UCI option is the only way to name a fork's
        # manifest, repo or GitHub API mirror, and a box that never set one had
        # no way to point the updater at either at all. Self-contained
        # recorder, the same shape as the azure block above.
        channel_strings = (
            ("update_repo", "UPDATE_REPO"),
            ("update_url", "UPDATE_URL"),
            ("upstream_api_base", "UPSTREAM_API_BASE"),
        )

        def start_channel(option, value):
            captured = os.path.join(tmp, "procd_channel.log")
            open(captured, "w").close()
            injected = (
                "CFG_enabled=1\n"
                "CFG_port=20130\n"
                "CFG_host=''\n"
                "CFG_data_dir=" + sh_path(data_dir) + "\n"
                "CFG_auto_update=0\n"
                "CFG_jwt_secret=''\n"
                "CFG_log_level=info\n"
                "CFG_healthcheck=0\n"
                "CFG_open_lan=0\n"
                "CFG_" + option + "=" + shquote(value) + "\n"
            )
            recorder = ("procd_set_param() { printf '%s\\n' \"$*\" >> \""
                        + sh_path(captured) + "\"; }\n")
            path = os.path.join(tmp, "start_channel.sh")
            write(path, prelude + recorder + injected + retarget(body)
                  + "\nstart_service\n")
            r = run([sh, path], env, cwd=tmp)
            r.procd = open(captured).read()
            return r

        for option, env_name in channel_strings:
            # Empty is the packaged default and exports nothing: a set-but-empty
            # variable is what a LuCI form that cleared its field leaves behind,
            # and the gateway reads "" and keeps its own channel either way -
            # the box state every install ships in.
            r = start_channel(option, "")
            case("%s '' exports nothing" % option,
                 env_name not in r.procd,
                 "procd params: %r" % (r.procd,))
            case("%s '' does not abort start" % option,
                 r.returncode == 0 and r.stderr.strip() == "",
                 "exit %d, stderr %r" % (r.returncode, r.stderr[-200:]))
        # The manifest URL is a URL that carries a path - the packaged one
        # names version.json behind a host - so the guard is the scheme plus a
        # length bound, the same shape the GitHub mirrors above carry.
        for good in ("https://raw.example.com/9router-go/main/version.json",
                     "http://127.0.0.1:20130/manifest"):
            r = start_channel("update_url", good)
            case("update_url %s becomes UPDATE_URL" % good,
                 ("env UPDATE_URL=%s" % good) in r.procd,
                 "procd params: %r" % (r.procd,))
            case("update_url %s does not abort start" % good,
                 r.returncode == 0 and r.stderr.strip() == "",
                 "exit %d, stderr %r" % (r.returncode, r.stderr[-200:]))
        for bad in ("raw.example.com/version.json",
                    "ftp://raw.example.com/version.json",
                    "https://" + "a" * 600):
            r = start_channel("update_url", bad)
            case("update_url %r exports nothing"
                 % (bad[:40] + ("..." if len(bad) > 40 else ""),),
                 "UPDATE_URL" not in r.procd
                 and r.returncode == 0 and r.stderr.strip() == "",
                 "procd params: %r, exit %d, stderr %r"
                 % (r.procd, r.returncode, r.stderr[-200:]))
        # The API base is a mirror base, not an origin: a proxy in front of
        # api.github.com carries the upstream path behind its host, so the
        # scheme plus the bound is the whole guard again.
        for good in ("https://api.example.com",
                     "https://ghproxy.net/https://api.github.com"):
            r = start_channel("upstream_api_base", good)
            case("upstream_api_base %s becomes UPSTREAM_API_BASE" % good,
                 ("env UPSTREAM_API_BASE=%s" % good) in r.procd,
                 "procd params: %r" % (r.procd,))
            case("upstream_api_base %s does not abort start" % good,
                 r.returncode == 0 and r.stderr.strip() == "",
                 "exit %d, stderr %r" % (r.returncode, r.stderr[-200:]))
        for bad in ("api.example.com", "HTTPS://api.example.com",
                    "https://" + "a" * 600):
            r = start_channel("upstream_api_base", bad)
            case("upstream_api_base %r exports nothing"
                 % (bad[:40] + ("..." if len(bad) > 40 else ""),),
                 "UPSTREAM_API_BASE" not in r.procd
                 and r.returncode == 0 and r.stderr.strip() == "",
                 "procd params: %r, exit %d, stderr %r"
                 % (r.procd, r.returncode, r.stderr[-200:]))
        # The repo is one slug the gateway builds the releases URL from, so the
        # guard is the byte set a slug carries plus a magnitude bound.
        for good in ("luqman-v1/9router-go", "my-org/my_fork.9"):
            r = start_channel("update_repo", good)
            case("update_repo %s becomes UPDATE_REPO" % good,
                 ("env UPDATE_REPO=%s" % good) in r.procd,
                 "procd params: %r" % (r.procd,))
            case("update_repo %s does not abort start" % good,
                 r.returncode == 0 and r.stderr.strip() == "",
                 "exit %d, stderr %r" % (r.returncode, r.stderr[-200:]))
        for bad in ("luqman-v1/9router-go?tab=readme", "a b", "x" * 129):
            r = start_channel("update_repo", bad)
            case("update_repo %r exports nothing"
                 % (bad[:40] + ("..." if len(bad) > 40 else ""),),
                 "UPDATE_REPO" not in r.procd
                 and r.returncode == 0 and r.stderr.strip() == "",
                 "procd params: %r, exit %d, stderr %r"
                 % (r.procd, r.returncode, r.stderr[-200:]))
        # 9z. the Antigravity project-onboarding retries reach procd as
        # ONBOARD_MAX_ATTEMPTS and ONBOARD_RETRY_DELAY_MS. The gateway reads
        # both from its environment for project onboarding retries
        # (antigravity_project.go), and 0 — the packaged default — means
        # its own numbers rather than zero attempts, so an empty or refused
        # option exports nothing and the gateway's defaults stand.
        # Self-contained recorder: this block defines its own procd_set_param
        # so it shares no line with the other harness cases.
        def start_onboard(option, value):
            captured = os.path.join(tmp, "procd_onboard.log")
            open(captured, "w").close()
            injected = (
                "CFG_enabled=1\n"
                "CFG_port=20130\n"
                "CFG_host=''\n"
                "CFG_data_dir=" + sh_path(data_dir) + "\n"
                "CFG_auto_update=0\n"
                "CFG_jwt_secret=''\n"
                "CFG_log_level=info\n"
                "CFG_healthcheck=0\n"
                "CFG_open_lan=0\n"
                "CFG_" + option + "=" + shquote(value) + "\n"
            )
            recorder = ("procd_set_param() { printf '%s\\n' \"$*\" >> \""
                        + sh_path(captured) + "\"; }\n")
            path = os.path.join(tmp, "start_onboard.sh")
            write(path, prelude + recorder + injected + retarget(body)
                  + "\nstart_service\n")
            r = run([sh, path], env, cwd=tmp)
            r.procd = open(captured).read()
            return r

        for option, env_name, good, wide in (
                ("onboard_max_attempts", "ONBOARD_MAX_ATTEMPTS", "3",
                 "12345"),
                ("onboard_retry_delay_ms", "ONBOARD_RETRY_DELAY_MS", "500",
                 "12345678")):
            r = start_onboard(option, good)
            case("%s %s becomes %s" % (option, good, env_name),
                 ("env %s=%s" % (env_name, good)) in r.procd,
                 "procd params: %r" % (r.procd,))
            case("%s %s does not abort start" % (option, good),
                 r.returncode == 0 and r.stderr.strip() == "",
                 "exit %d, stderr %r" % (r.returncode, r.stderr[-200:]))
            # 0 reads as the gateway's own number rather than zero attempts,
            # so it exports nothing — and so does a value wider than the
            # bound its range test needs, because `[` cannot parse one and
            # every start would print the shell's own error about it.
            for value in ("", "0", "abc", "-1", wide):
                r = start_onboard(option, value)
                case("%s %r exports nothing" % (option, value),
                     env_name not in r.procd,
                     "procd params: %r" % (r.procd,))
                case("%s %r does not abort start" % (option, value),
                     r.returncode == 0 and r.stderr.strip() == "",
                     "exit %d, stderr %r" % (r.returncode, r.stderr[-200:]))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    # 9q. The README's "What is here" table must name every workflow the repo
    # ships: it listed four of five, so a reader of the table learned the repo
    # has no automatic release path while gateway-release.yml cuts every
    # release tag the gateway dispatches. The row names the dispatch trigger
    # and the replayed release.sh path, the two facts the table gives for the
    # other workflows. Placed here, away from the end-of-file docs gates, so
    # concurrent harness cases never share a hunk.
    repo_root = os.path.dirname(src)
    wf_dir = os.path.join(repo_root, ".github", "workflows")
    readme_text = text_of(os.path.join(repo_root, "README.md")) or ""
    missing = [f for f in sorted(os.listdir(wf_dir))
               if f.endswith(".yml") and f not in readme_text]
    case("the README table names every workflow file",
         not missing, "missing from README: %r" % (missing,))

    # The docs gate for the healthcheck_backoff magnitude bound. The script
    # clamps a value wider than six digits to 0, and the threshold and timeout
    # rows each name their bound beside the option, but the backoff row, its
    # paragraph and the config comment described only the non-numeric
    # refusal: an operator pasting a stuck 99999999 into the option got a
    # watchdog that probes every minute, and no text said why.
    docs_path = os.path.join(os.path.dirname(src), "docs", "OPENWRT.md")
    docs_lines = (text_of(docs_path) or "").splitlines()
    row_i = next((i for i, line in enumerate(docs_lines)
                  if "uci get 9router-go.main.healthcheck_backoff" in line), None)
    row_text = "\n".join(docs_lines[row_i:row_i + 5]) if row_i is not None else ""
    case("the docs' healthcheck_backoff row names the six-digit bound",
         row_i is not None and "six digits" in row_text,
         "docs row at %s:%s reads %r" % (docs_path, row_i, row_text[:200]))
    para_i = next((i for i, line in enumerate(docs_lines)
                   if "healthcheck_backoff` (minutes" in line), None)
    para_text = "\n".join(docs_lines[para_i:para_i + 14]) if para_i is not None else ""
    case("the docs' backoff paragraph names the six-digit bound",
         para_i is not None and "six digits" in para_text,
         "docs paragraph at %s:%s reads %r"
         % (docs_path, para_i, para_text[:200]))
    conf_lines = (text_of(os.path.join(src, "9router-go.config")) or "").splitlines()
    opt_i = next((i for i, line in enumerate(conf_lines)
                  if "option healthcheck_backoff" in line), None)
    comment_text = "\n".join(conf_lines[max(0, opt_i - 8):opt_i]) if opt_i is not None else ""
    case("the config's healthcheck_backoff comment names the six-digit bound",
         opt_i is not None and "six digits" in comment_text,
         "config comment reads %r" % (comment_text[:200],))

    # The docs gate for log_file's absolute-path rule. The init script's
    # case guard refuses any log_file that does not begin with '/' — it
    # logs the refusal and clears the value, so the gateway stays on
    # stdout — but the log-options paragraph described only the empty
    # default and the /tmp preference: an operator who stored a relative
    # value got no file and no stated reason. AGENTS.md requires every
    # shipped bound to be in the doc.
    docs_path = os.path.join(os.path.dirname(src), "docs", "OPENWRT.md")
    docs_lines = (text_of(docs_path) or "").splitlines()
    logpara_i = next((i for i, line in enumerate(docs_lines)
                      if "The log options are opt-in on purpose" in line), None)
    logpara_text = ("\n".join(docs_lines[logpara_i:logpara_i + 12])
                    if logpara_i is not None else "")
    case("the docs' log-options paragraph names log_file's absolute-path rule",
         logpara_i is not None
         and "absolute path" in logpara_text
         and "stdout only" in logpara_text,
         "docs paragraph at %s:%s reads %r"
         % (docs_path, logpara_i, logpara_text[:200]))

    # 9o. The docs must describe the launcher's real Python-3 probe, not the
    # `-V` probe it replaced. scripts/python runs a version gate
    # (`sys.version_info >= (3, 8)`) on each candidate, so a Python 2 that
    # answers -V is refused and a Store stub that exits non-zero is skipped
    # (#340). Both doc files used to claim the launcher "runs -V", describing
    # the probe that accepted the Python 2 both suites die on.
    repo_root = os.path.dirname(src)
    for doc_rel in (os.path.join("docs", "OPENWRT.md"), "README.md"):
        doc_path = os.path.join(repo_root, doc_rel)
        doc_text = text_of(doc_path) or ""
        gate = ("version_info" in doc_text) or ("a Python 3" in doc_text)
        case("the docs describe the launcher's Python-3 version gate, not -V (%s)"
             % doc_rel,
             gate and "runs `-V`" not in doc_text,
             "%s: gate-wording=%r still-claims-runs--V=%r"
             % (doc_rel, gate, "runs `-V`" in doc_text))

    # 9p. AGENTS.md's kiri command comment must name the releases the script
    # actually boots: the comment said four (18.06/21.02/23.05/24.10) while
    # the script's VERSIONS default ships six, and the file-map row beside it
    # already named all six. The command list is where a reader checks what
    # the suite covers before running it.
    kiri_versions = re.search(
        r'^VERSIONS="([^"]+)"',
        text_of(os.path.join(repo_root, "scripts", "openwrt-kiri-test.sh")) or "",
        re.M)
    releases = kiri_versions.group(1).split() if kiri_versions else []
    shorts = [".".join(v.split(".")[:2]) for v in releases]
    agents_lines = (text_of(os.path.join(repo_root, "AGENTS.md")) or "").splitlines()
    kiri_comment = next((l for l in agents_lines
                         if "openwrt-kiri-test.sh" in l and "via kiri" in l), "")
    case("AGENTS.md's kiri command comment names every release the script boots",
         len(shorts) > 0 and all(s in kiri_comment for s in shorts),
         "comment %r vs VERSIONS %r" % (kiri_comment, releases))

    failed = [c for c in cases if not c[1]]
    for name, ok, detail in cases:
        print("[%s] %s%s" % ("PASS" if ok else "FAIL", name,
                             "" if ok else " -- " + detail))
    print("\n%d/%d passed" % (len(cases) - len(failed), len(cases)))
    if failed:
        print("FAILED: " + ", ".join(n for n, _, _ in failed))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
