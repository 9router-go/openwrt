# 9router-go-openwrt — Agent Operating Manual

> Scope of this repository, in one line: it **packages** [9router-go](https://github.com/luqman-v1/9router-go) for OpenWrt. It does not contain, build, or modify the gateway source tree.

The gateway lives in `luqman-v1/9router-go`. This repo consumes its **release artifacts** and turns them into `.ipk` packages, an opkg feed index, a LuCI page, and the VM suite that proves the package installs on a real OpenWrt image. That boundary is the single most important fact about working here: a change that reaches for the gateway's source belongs upstream.

The behavioral contract this repo must satisfy has two faces:

1. **With the gateway** — package layout, paths, UCI options, the procd service, the launcher/runtime-copy split, the helpers, the LuCI page. These mirror `openwrt/` upstream and must stay in step.
2. **With OpenWrt itself** — `opkg`, `procd`, `uci`, busybox shell, LuCI Lua, `sysupgrade`. Everything must run on an **18.06 userspace** (no base64, no pgrep, no GNU tools) because that is the floor this package advertises.

Upstream's own [AGENTS.md](https://github.com/luqman-v1/9router-go/blob/main/AGENTS.md) governs the gateway. Read it when a bug here turns out to be gateway behavior. The sections that apply to this repo are §4 (Go engineering), §4.F (dependencies/portability), §4.G (small hardware), §7 (sync workflow) and §8 (commands). The rest — §1 upstream references, §3 provider isolation, §6 dashboard/SPA, §5 BDD-style Svelte — are about a tree that is not here; see the mapping in §3 of this file.

---

## 1. Identity & Stack

| | |
|---|---|
| Repository | `github.com/helmiau/9router-go-openwrt` |
| Module | `github.com/helmiau/9router-go-openwrt` (Go 1.27.4) |
| Binary consumed | `luqman-v1/9router-go` releases, asset `9router-go-<GOOS>-<GOARCH>` |
| Deployment target | OpenWrt **≥ 18.06**, x86/64 and the ARM targets `IPK_ARCHES` names |
| Minimum userspace | busybox `sh`, `uci`, `procd`, `opkg`; LuCI Lua (not JS) |
| Test surfaces | `go test ./...`, `python3 scripts/openwrt-shell-harness.py`, `python3 scripts/openwrt-vm-test.py` (QEMU) |
| CI | `.github/workflows/openwrt-vm-test.yml`, one job, ~25 min, required status check |

### File map

| Path | Role | Risk |
|---|---|---|
| `openwrt/9router-go.init` | procd service, UCI → env export, firewall rules, healthcheck cron | **highest** — runs on every boot of every install |
| `openwrt/postinst` | install/upgrade: runtime copy, data dir, service start, print URL | high |
| `openwrt/prerm` | removal: cleanup, keeps user data | high |
| `openwrt/9router-go.config` | UCI defaults (`/etc/config/9router-go`) | medium — survives upgrade |
| `openwrt/9router-go.wrapper` | launcher prefers `/opt/9router/bin` over squashfs copy | medium |
| `openwrt/9router-go-backup` | db + uploads backup, WAL handling | medium |
| `openwrt/9router-go-feed` | idempotent feed registration | medium |
| `openwrt/9router-go-healthcheck` | cron probe, restart on consecutive `/health` failures | medium |
| `openwrt/9router-go.keep.d` | names `/opt/9router/db` and `/opt/9router/uploads` to `sysupgrade` keep | low lines, **fatal when wrong**: without it the db is discarded on every flash |
| `openwrt/luci-app-9router-go/` | LuCI page, ACL, rpcd controller | medium |
| `tools/ipkbuild/` | the ipk tarballs + `Packages` index, in pure Go | **high** — one tool owns every artifact |
| `scripts/openwrt-vm-test.py` | QEMU install of a real image, asserts procd start, feed lifecycle, firewall, removal | high |
| `scripts/openwrt-shell-harness.py` | runs the packaged shell scripts against stubs, no VM | medium |
| `Makefile` | `ipk`, `ipk-bins`, `test` | medium |
| `docs/OPENWRT.md` | operator-facing reference; user-visible behavior | medium |

---

## 2. Golden Rules

### MUST

- **MUST NOT build the gateway here.** `make ipk-bins` downloads the released binary; that is deliberate and documented in the Makefile. A package that builds from source names a build nobody published, and the repo exists to keep that impossible.
- **MUST keep every shipped script runnable on an 18.06 userspace.** No `base64`, no `pgrep`, no `readlink -f`, no `local` outside a function, no bashisms, no GNU `--long` options. Use `command -v` for presence checks (as the existing helpers do).
- **MUST verify CRLF absence.** `git config core.autocrlf` and editors silently rewrite files; `TestNoCarriageReturnsInScripts` is the gate. The `.gitattributes` (`* text=auto eol=lf`) handles tracked text; a script added without it is the failure this test exists for.
- **MUST keep the package binary and the runtime copy coherent.** The launcher prefers `/opt/9router/bin/9router-go`; `postinst` writes `/etc/9router-go/runtime-version`; a later `opkg upgrade` compares it with `@VERSION@` and overwrites the runtime copy when the package is newer. Touch one of the three and re-read the other two.
- **MUST keep UCI options round-tripping** from `9router-go.init` → environment variables the gateway reads. The `docs/OPENWRT.md` tables list the options; an option added to the init script and not documented is a regression.
- **MUST keep the DB and uploads in the `sysupgrade` keep set** (`9router-go.keep.d` + `/lib/upgrade/keep.d/9router-go`). `TestSysupgradeKeepsDatabase` and `TestBackupCoversUploads` are the gates.
- **MUST NOT open the WAN.** `open_lan` writes one LAN-input rule (`9router-go-allow-lan`) and nothing else. `TestIpkArchiveLayout` and the VM lifecycle walk assert the rule follows the option and disappears on removal.
- **MUST add a test for any change to `tools/ipkbuild/` behavior** — layout, index/file agreement, architecture aliasing, mode bits, Lua tree, CRLF. Table-driven, `testing.T` only. This is the rule upstream AGENTS.md §5 states and this repo's existing test file already follows.
- **MUST keep `tools/ipkbuild` dependency-free.** Standard library only, no new `go.mod` requires. `go.mod` is `require`-empty today and must stay that way — the tool has to build on a maintainer's machine with no module downloads.
- **MUST run the shell harness after touching any `openwrt/` script** (`python3 scripts/openwrt-shell-harness.py --src openwrt`). It is the only check that exercises idempotency (the firewall rule shipped non-idempotent once: `uci add` created an anonymous section and every start appended a rule).
- **MUST add the shell-harness / VM assertion for a behavior change in a runtime path**, not a unit test of a helper. A helper test passes while the script it wraps regresses.
- **MUST keep `docs/OPENWRT.md` true.** It is the operator's contract: install paths, UCI options, the WAL/`-wal` handling, the backup and tunnel notes, the architecture matrix. A shipped behavior change with a stale doc is a defect.

### MUST NOT

- **MUST NOT port upstream's dashboard/SPA rules into this repo.** There is no `web/` here, no Bun, no Vite, no Svelte. §6.F/G (client weight, first paint, icon font) and `make vet-svelte` do not apply and must not be added.
- **MUST NOT touch `CHANGELOG.md` in a PR** if this repo adopts the fragment model (§5). `.changes/<pr>-<slug>.md` instead.
- **MUST NOT reproduce upstream's provider-isolation rules** (`AGENTS.md` §3 at `luqman-v1/9router-go`). There are no providers, models, or aliases in this tree. What does apply is the *shape* of that rule: never let packaging logic know gateway internals it does not own.
- **MUST NOT add a workflow file that CI cannot run.** Every step here must terminate inside the job's 40-minute budget with no secret, no browser, and no Bun. A step whose failure mode is "the file was deleted" (e.g. `cd web`) does not belong.
- **MUST NOT weaken a test to make it pass.** A changed expectation is a question about the contract, not an answer. If the old assertion was right, the code is wrong.
- **MUST NOT introduce a second build path.** `make ipk` is the only producer of `dist/ipk/`. Hand-built packages, or an index written by anything other than `tools/ipkbuild`, make the feed disagree with the artifacts.
- **MUST NOT widen a test's skip to green.** The VM suite is skipped by the scope step only when the diff truly touches nothing OpenWrt; that is fail-open on purpose, and a paths-filtered job would hang every unrelated PR on "Expected".

---

## 3. Architecture Boundary: what comes from upstream, what lives here

The packaging assets under `openwrt/` mirror upstream's `luqman-v1/9router-go/openwrt/`. They are not copies to diverge silently from — but the *consumer* of them is this repo, so a divergence is only correct when it is deliberate and documented.

| Concern | Lives in | Notes |
|---|---|---|
| procd service, UCI defaults, helpers, init/prerm, keep.d | here, mirrors upstream `openwrt/` | as of this manual: `9router-go.init`, `postinst`, `prerm`, `9router-go.config`, `9router-go.wrapper`, `9router-go-healthcheck`, `9router-go-feed`, `9router-go-backup`, `9router-go.keep.d` are **byte-identical** to upstream `main` |
| ipk/luci packaging, feed index | **only here** | `tools/ipkbuild/`, the Makefile |
| VM + shell test suites | **only here** | `scripts/` |
| LuCI page + ACL | **only here** | `openwrt/luci-app-9router-go/` |
| The gateway binary, its DB, its dashboard | upstream | consumed as a release artifact |

Rule: when a packaging script is fixed here, the fix is **also** a candidate for upstream. Say so in the PR body; do not silently fork. Upstream's §7 (branch from clean `origin/main`, PR targets `main`, changelog fragment per PR) applies to that upstreaming work.

---

## 4. Commands

```sh
go test ./...               # the unit suite (ipkbuild: layout, index, aliases, echoes)
gofmt -l .                  # must print nothing
go vet ./...

make ipk                     # every architecture into dist/ipk/ (downloads binaries)
make ipk IPK_ARCHES='x86_64=dist/ipk-bin/linux-amd64'
make test                    # shorthand for the ipkbuild unit tests

python3 scripts/openwrt-shell-harness.py --src openwrt   # no VM, seconds
python3 scripts/openwrt-vm-test.py \
  --image openwrt-18.06.9-x86-64-combined-ext4.img \
  --ipk-dir dist/ipk/x86_64 --version "$VERSION"        # real QEMU boot
```

The VM suite costs ~25 minutes and needs `qemu-system-x86`; run it for anything that touches the service start, the feed lifecycle, the firewall path, or the uninstall path. The shell harness is the fast gate for everything else.

---

## 5. Changelog & versioning

- Version comes from the **release tag** (`git describe --tags`), overridable with `VERSION=`. The package's `@VERSION@` and the feed's index entry both derive from it; they must agree with the binary the feed actually serves.
- Changelog: this repo has no `CHANGELOG.md` today. If one is introduced, adopt upstream's fragment model (`.changes/<pr>-<slug>.md`, merged only at release) rather than a contested `[Unreleased]` section. That is upstream AGENTS.md §7.6, and the reason is theirs: GitHub's web merge button ignores `.gitattributes` merge drivers, so per-PR fragments are the only conflict-free shape.

---

## 6. Definition of Done

A change is done when **all** of these hold:

- [ ] `go test ./...` green after the last edit.
- [ ] `gofmt -l .` and `go vet ./...` clean.
- [ ] Touched an `openwrt/` package script → `python3 scripts/openwrt-shell-harness.py --src openwrt` green, and the case added/kept there.
- [ ] Touched the service start, feed lifecycle, firewall, upgrade, or removal → VM suite run (or the reason it was skipped stated).
- [ ] Touched `tools/ipkbuild/` → the archive layout, index/file agreement, mode-bit and no-CRLF assertions still hold, plus a new assertion for the new behavior.
- [ ] Touched a UCI option, a path, a helper, or a user-visible behavior → `docs/OPENWRT.md` updated in the same change.
- [ ] No `CHANGELOG.md` hunk if fragments are in use; no new `go.mod` require; no new workflow step that cannot run in this job.
- [ ] If the change corrects a divergence from upstream `openwrt/`, the PR says what upstream needs.

---

## 7. Known landmines

| Landmine | Why it bites | Guard |
|---|---|---|
| `web/` does not exist | A `cd web` step in CI fails the whole job; upstream's workflow has one, this repo must not | CI review; `ls web` returns nothing |
| No `VERSION` file | `cat VERSION` in a workflow, or the docs' local command, fails on a fresh clone | create it at release time, or drive `--version` from a tag |
| 18.06 userspace floor | `base64`/`pgrep`/GNU flags absent → helper fails at runtime on old routers | shell harness + VM boot of 18.06.9 |
| `OPKG` TLS dependencies | `libustream-*` and `ca-bundle` needed for the https feed; a minimal image has neither, and `opkg` prints `SSL support not available`, naming neither | `9router-go-feed add` checks before registering |
| Squashfs read-only | self-update over the package binary fails or corrupts the image | launcher/runtime-copy split; `runtime-version` record |
| `GOMEMLIMIT` parse | a malformed value is fatal at start; an oversized one is `fatal error: malformed GOMEMLIMIT` | guards in `9router-go.init` (numeric check + clamp to 1048576 MiB) |
| `RLIMIT_NOFILE` | Go reserves a huge address space, so an `RLIMIT_AS` kills the process at start with a small heap | soft+hard nofile, not `limits as=` |
| procd respawn covers exit only | respawn restarts a process that died; it does not restart one that is alive with a wedged listener | `9router-go-healthcheck` cron probe |
| `status` is not a registered rc.common action on 18.06/19.07 | the probe gate must treat help text as "cannot decide" and probe anyway, or a wedged gateway goes un-restarted | gate reads `status`, skips only an explicit stopped verdict |
| 32-bit MIPS | `modernc.org/sqlite` has no mips/mipsle port → the gateway cannot be built there at all | architecture table in `docs/OPENWRT.md` |
| `@VERSION@` placeholder leaking | control file, index, and `postinst` all derive from it; a leaked placeholder ships in the artifact | grep `@VERSION@` before shipping; `tools/ipkbuild` replaces it in `control.in`-derived scripts |

### 7.1 Open defects found while writing this manual

These are reproduced facts, not speculation. Each is a divergence between what this repo claims and what it does.

| # | Defect | Evidence | Fix |
|---|---|---|---|
| 1 | **CI fails on every run.** `Build Web SPA` runs `cd web && bun install --frozen-lockfile && bun run build`; there is no `web/` in this repo | workflow run #46780124765, `cd: web: No such file or directory`, exit 1; `ls` of the tree has no `web/` | drop the Bun steps and the SPA build from `openwrt-vm-test.yml` — they belong to upstream's copy of that workflow |
| 2 | **`VERSION` is read but does not exist.** `docs/OPENWRT.md`'s local run command and the workflow's `VERSION="$(cat VERSION)"` both fail on a fresh clone | `git ls-tree main` has no `VERSION`; `cat VERSION` errors | create `VERSION` at release time, or drive `--version` from the tag everywhere |
| 3 | **`openwrt/control.in` was empty** in this repo while upstream's carries `Maintainer:` and `License:` — the package shipped with `readMetadata`'s defaults, losing the "no placeholder maintainer" guarantee `tools/ipkbuild` documents | `wc -c openwrt/control.in` = 0; upstream's = 493 bytes | **fixed in this change**: identity fields restored | 
| 4 | `docs/OPENWRT.md` documents `.github/workflows/opkg-feed.yml` and "the release workflow", which do not exist here | `ls .github/workflows` shows only `openwrt-vm-test.yml` | **fixed in this change**: doc now describes the one workflow that ships |

Defect 1 is why the required status check is red on `main` today. #1, #3 and #4 are fixed in this change; #2 is now covered by `VERSION` in the tree and by the doc rewording, but the file still has to be bumped at release time — that is a release-time step, not a code change.

---

## 8. Review checklist (for a PR touching this repo)

- [ ] No `cd web`, `bun`, `vite`, `svelte` anywhere in the diff.
- [ ] No new `go.mod` require; `go mod tidy` is a no-op.
- [ ] Every shipped script has LF endings and a 0755/0644 mode asserted by the ipkbuild table.
- [ ] A UCI option, a path, or a helper changed → `docs/OPENWRT.md` diff in the same PR.
- [ ] A behavior change has its assertion in `tools/ipkbuild/main_test.go`, the shell harness, or the VM walkthrough — whichever is the cheapest that can actually fail on the regression.
- [ ] The diff names whether the change needs to be upstreamed to `luqman-v1/9router-go/openwrt/`.

---

## 9. Tooling notes observed in this repo

- No `make` in some local Windows environments: read the Makefile target and run the underlying command, or use `go run ./tools/ipkbuild …` / `go test ./tools/ipkbuild/` directly.
- Python suites are stdlib-only (`argparse`, `tempfile`, `subprocess`, `shutil`); run with `python3`, no venv needed.
- `python -m py_compile` is the cheapest syntax gate for a `scripts/` edit before running either suite.
- The shell harness prints `SKIP` (exit 0) when no POSIX shell is on PATH; that is not a pass. Read the output.
- `upstream` asset URLs are `https://github.com/luqman-v1/9router-go/releases/download/v<VERSION>/9router-go-<GOOS>-<GOARCH>` — note the `dist/ipk-bin/linux-amd64`-style path in the Makefile maps to the *asset name*, not to a path in this repo.

---

*Grounding: every claim above was read from this repository's files and from `luqman-v1/9router-go`'s `AGENTS.md`, `openwrt/`, and `.github/workflows/` at the time of writing. Re-verify a line/version/step before relying on it.*