# 9router-go/openwrt — Agent Operating Manual

> Scope of this repository, in one line: it **packages** [9router-go](https://github.com/luqman-v1/9router-go) for OpenWrt. It does not contain, build, or modify the gateway source tree.

The gateway lives in `luqman-v1/9router-go`. This repo consumes its **release artifacts** and turns them into `.ipk` packages, an opkg feed index, a LuCI page, and the VM suite that proves the package installs on a real OpenWrt image. That boundary is the single most important fact about working here: a change that reaches for the gateway's source belongs upstream.

The behavioral contract this repo must satisfy has two faces:

1. **With the gateway** — package layout, paths, UCI options, the procd service, the launcher/runtime-copy split, the helpers, the LuCI page. The gateway consumes these on the device, so they track the gateway's actual behaviour — which is read from the gateway's source and handlers, not from a mirror (see §3).
2. **With OpenWrt itself** — `opkg`, `procd`, `uci`, busybox shell, LuCI Lua, `sysupgrade`. Everything must run on an **18.06 userspace** (no base64, no pgrep, no GNU tools) because that is the floor this package advertises.

Upstream's own [AGENTS.md](https://github.com/luqman-v1/9router-go/blob/main/AGENTS.md) governs the gateway. Read it when a bug here turns out to be gateway behavior. The sections that apply to this repo are §4 (Go engineering), §4.F (dependencies/portability), §4.G (small hardware), §7 (sync workflow) and §8 (commands). The rest — §1 upstream references, §3 provider isolation, §6 dashboard/SPA, §5 BDD-style Svelte — are about a tree that is not here; see the mapping in §3 of this file.

---

## 1. Identity & Stack

| | |
|---|---|
| Repository | `github.com/9router-go/openwrt` |
| Module | `github.com/9router-go/openwrt` (Go 1.27.4) |
| Binary consumed | `luqman-v1/9router-go` releases, asset `9router-go-<GOOS>-<GOARCH>` |
| Deployment target | OpenWrt **≥ 18.06**, x86/64 and the ARM targets `IPK_ARCHES` names |
| Minimum userspace | busybox `sh`, `uci`, `procd`, `opkg`; LuCI Lua (not JS) |
| Test surfaces | `go test ./...`, `scripts/python scripts/openwrt-shell-harness.py`, `scripts/python scripts/openwrt-vm-test.py` (QEMU) |
| CI | `.github/workflows/openwrt-vm-test.yml` (one job, ~25 min, required status check); `build-ipk.yml` builds every architecture into an artifact; `release.yml` calls it on a `v*` tag and publishes the release |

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
| `.github/workflows/build-ipk.yml` | push/PR/manual: one job per OpenWrt release, builds every architecture, uploads `ipk-<release>`; the `workflow_call` target of `release.yml` | high — the only producer of published packages |
|`.github/workflows/gateway-release.yml`|gateway dispatch: replays `scripts/release.sh --yes <tag>` (bump, fold, commit, tag, push), then dispatches `release.yml` for that tag|high — CI cuts release tags, but only through the same script a human runs|
|`.github/workflows/release.yml`|tag push: verifies the version, calls `build-ipk.yml`, merges the per-release artifacts and attaches them to the release|high — a wrong version publishes packages naming another release|
|`.github/workflows/watch-upstream.yml`|daily: newest stable vs `version.json` and newest pre-release vs `VERSION` → one tracker issue, closed when both are current; never writes a version file or a tag|low|
|`scripts/upstream-release-check.sh`|the watcher's logic; `--dry-run` prints what it would file|low|
| `scripts/openwrt-kiri-test.sh` | boots 18.06/19.07/21.02/22.03/23.05/24.10 as kiri containers, installs the built `.ipk`, asserts service/health/reinstall/removal | high — the only local test of the real procd path |
| `Makefile` | `ipk`, `ipk-all`, `ipk-bins`, `test`, `changelog-merge`, `version`; `OPENWRT_VERSION` selects a release's arch set | medium |
| `docs/OPENWRT.md` | operator-facing reference; user-visible behavior | medium |
| `VERSION` | the gateway release `make ipk-bins` downloads and the packages name | **high** — one character off and a build fetches the wrong binary |
| `version.json` | the newest **stable** release on the stable channel | high — a pre-release named here is offered to every install |
| `scripts/bump-version.sh`, `scripts/release.sh` | the only writers of the two version files | high |
| `internal/changelogfrag/` | assembles `CHANGELOG.md` + the per-PR fragments; the release-time merge | medium |
| `cmd/changelog-merge/` | `make changelog-merge` CLI — the only other writer of `CHANGELOG.md` | medium |
| `CHANGELOG.md` | written by exactly one step, at release time | medium |

---

## 2. Golden Rules

### MUST

- **MUST NOT build the gateway here.** `make ipk-bins` downloads the released binary; that is deliberate and documented in the Makefile. A package that builds from source names a build nobody published, and the repo exists to keep that impossible.
- **MUST keep every shipped script runnable on an 18.06 userspace.** No `base64`, no `pgrep`, no `readlink -f`, no `local` outside a function, no bashisms, no GNU `--long` options. Use `command -v` for presence checks (as the existing helpers do).
- **MUST verify CRLF absence.** `git config core.autocrlf` and editors silently rewrite files; `TestNoCarriageReturnsInScripts` is the gate. The `.gitattributes` (`* text=auto eol=lf`) handles tracked text; a script added without it is the failure this test exists for.
- **MUST keep the package binary and the runtime copy coherent.** The launcher prefers `/opt/9router/bin/9router-go`; `postinst` writes `/etc/9router-go/runtime-version`; a later `opkg upgrade` compares it with `@VERSION@` and overwrites the runtime copy when the package is newer. Touch one of the three and re-read the other two.
- **MUST keep every packaged architecture runnable.** `IPK_ARCHES` may name only architectures a published asset can serve: `x86_64=linux-amd64` and the `aarch64_*` names on `linux-arm64`. There is no `linux-arm` asset, so the 32-bit `arm_cortex-*` names are not packaged; mapping them to `linux-arm64` once shipped a package `opkg` installed and the router could not exec. `tools/ipkbuild` reads the ELF class/machine and refuses a mismatch.
- **MUST keep UCI options round-tripping** from `9router-go.init` → environment variables the gateway reads. The `docs/OPENWRT.md` tables list the options; an option added to the init script and not documented is a regression.
- **MUST keep the DB and uploads in the `sysupgrade` keep set** (`9router-go.keep.d` + `/lib/upgrade/keep.d/9router-go`). `TestSysupgradeKeepsDatabase` and `TestBackupCoversUploads` are the gates.
- **MUST NOT open the WAN.** `open_lan` writes one LAN-input rule (`9router-go-allow-lan`) and nothing else. `TestIpkArchiveLayout` and the VM lifecycle walk assert the rule follows the option and disappears on removal.
- **MUST add a test for any change to `tools/ipkbuild/` behavior** — layout, index/file agreement, architecture aliasing, mode bits, Lua tree, CRLF. Table-driven, `testing.T` only. This is the rule upstream AGENTS.md §5 states and this repo's existing test file already follows.
- **MUST keep `tools/ipkbuild` dependency-free.** Standard library only, no new `go.mod` requires. `go.mod` is `require`-empty today and must stay that way — the tool has to build on a maintainer's machine with no module downloads.
- **MUST run the shell harness after touching any `openwrt/` script** (`scripts/python scripts/openwrt-shell-harness.py --src openwrt`). It is the only check that exercises idempotency (the firewall rule shipped non-idempotent once: `uci add` created an anonymous section and every start appended a rule). Use `scripts/python`, never `python3` by name: on Windows `python3` resolves to the Microsoft Store stub, which exits non-zero without running anything.
- **MUST add the shell-harness / VM assertion for a behavior change in a runtime path**, not a unit test of a helper. A helper test passes while the script it wraps regresses.
- **MUST keep `docs/OPENWRT.md` true.** It is the operator's contract: install paths, UCI options, the WAL/`-wal` handling, the backup and tunnel notes, the architecture matrix. A shipped behavior change with a stale doc is a defect.

### MUST NOT

- **MUST NOT port upstream's dashboard/SPA rules into this repo.** There is no `web/` here, no Bun, no Vite, no Svelte. §6.F/G (client weight, first paint, icon font) and `make vet-svelte` do not apply and must not be added.
- **MUST NOT touch `CHANGELOG.md` in a PR** — write `.changes/<pr-number>-<slug>.md` instead (§5.B). A `CHANGELOG.md` hunk in a PR diff is a violation, not a nit.
- **MUST keep `scripts/release.sh` the only release path.** It is the only writer of `VERSION`/`version.json` and the only creator of a release tag, and CI does not change that: `.github/workflows/gateway-release.yml` replays it as `--yes` when the gateway dispatches `gateway-release`, so a CI-cut tag passes the same preflight, version gate and changelog fold a hand-cut one does. `watch-upstream.yml` may open or edit one tracker issue and nothing else; no workflow may bump a version or cut a tag by any other route.
- **MUST NOT hand-edit `VERSION` or `version.json`.** `scripts/bump-version.sh` owns which of the two move, and the prerelease guard is the whole point.
- **MUST NOT reproduce upstream's provider-isolation rules** (`AGENTS.md` §3 at `luqman-v1/9router-go`). There are no providers, models, or aliases in this tree. What does apply is the *shape* of that rule: never let packaging logic know gateway internals it does not own.
- **MUST NOT add a workflow file that CI cannot run.** Every step here must terminate inside the job's 40-minute budget with no secret, no browser, and no Bun. A step whose failure mode is "the file was deleted" (e.g. `cd web`) does not belong.
- **MUST NOT weaken a test to make it pass.** A changed expectation is a question about the contract, not an answer. If the old assertion was right, the code is wrong.
- **MUST NOT introduce a second build path.** `make ipk` is the only producer of `dist/ipk/`. Hand-built packages, or an index written by anything other than `tools/ipkbuild`, make the feed disagree with the artifacts.
- **MUST NOT widen a test's skip to green.** The VM suite is skipped by the scope step only when the diff truly touches nothing OpenWrt; that is fail-open on purpose, and a paths-filtered job would hang every unrelated PR on "Expected".

---

## 3. Architecture Boundary: what comes from upstream, what lives here

The packaging assets under `openwrt/` were once mirror copies of upstream's
`luqman-v1/9router-go/openwrt/`. Upstream deleted that tree
(`chore(openwrt): drop the OpenWrt package, LuCI app and opkg feed`, #1776), so
this repository is now the **sole owner** of every packaged script. There is
nothing left to drift from, and nothing to upstream — a fix here ships here.
Two scripts deliberately diverge from the last upstream state
(`a44b7164^`) and the divergence is documented in the repo itself:
`9router-go-feed` no longer defaults to the dead GitHub-Pages feed
(`.changes/7-feed-default-dead-url.md`), and `postinst` errors to the release
page when `add` is given no URL.

| Concern | Lives in | Notes |
|---|---|---|
| procd service, UCI defaults, helpers, init/prerm, keep.d | **only here** | sole owner since upstream #1776 removed its `openwrt/` tree; the two deliberate divergences from `a44b7164^` are named above |
| ipk/luci packaging, feed index | **only here** | `tools/ipkbuild/`, the Makefile |
| VM + shell test suites | **only here** | `scripts/` |
| LuCI page + ACL | **only here** | `openwrt/luci-app-9router-go/` |
| The gateway binary, its DB, its dashboard | upstream | consumed as a release artifact |

Rule: there is no upstreaming step any more. Say in the PR body which packaging
script changed and why, so a reviewer can diff it against `a44b7164^` when they
need the historical comparison.

---

## 4. Commands

```sh
go test ./...               # the unit suite (ipkbuild + changelogfrag)
gofmt -l .                  # must print nothing
go vet ./...

make ipk                     # every architecture into dist/ipk/ (downloads binaries)
make ipk-all                 # every release in OPENWRT_VERSIONS into dist/ipk/<release>/
make ipk OPENWRT_VERSION=23.05.6   # one release's arch set
make ipk IPK_ARCHES='x86_64=dist/ipk-bin/linux-amd64'
make test                    # shorthand for the ipkbuild unit tests
make version                 # VERSION, the version.json value, and the derived tag

make changelog-merge TAG=v1.9.11              # fold .changes/ into CHANGELOG.md
go run ./cmd/changelog-merge --tag v1.9.11 --dry-run   # preview, writes nothing

./scripts/bump-version.sh 1.9.17          # stable: moves VERSION + version.json
./scripts/bump-version.sh 1.10.0-exp.1    # experimental: moves VERSION only
./scripts/release.sh --dry-run 1.9.17     # preflight + plan, changes nothing
./scripts/release.sh 1.9.17               # bump + fold + commit + tag + push

scripts/python scripts/openwrt-shell-harness.py --src openwrt   # no VM, seconds
scripts/python scripts/openwrt-vm-test.py \
  --image openwrt-18.06.9-x86-64-combined-ext4.img \
  --ipk-dir dist/ipk/x86_64 --version "$VERSION"        # real QEMU boot
scripts/openwrt-kiri-test.sh                            # 18.06/19.07/21.02/22.03/23.05/24.10 via kiri
```

The VM suite costs ~25 minutes and needs `qemu-system-x86`; run it for anything that touches the service start, the feed lifecycle, the firewall path, or the uninstall path. The shell harness is the fast gate for everything else. `scripts/openwrt-kiri-test.sh` is the local counterpart to the VM suite: real procd as PID 1 in a container, no QEMU, but it needs `kiri` on `PATH` with its Docker context and only covers the x86_64 package.

---

## 5. Versioning & Changelog

### A. Two files name the gateway release, with different jobs

| File | Job | Moved by |
| --- | --- | --- |
| `VERSION` | the release `make ipk-bins` downloads and the packages name | every bump |
| `version.json` | the newest **stable** release on the stable channel | **stable bumps only** |

**An experimental bump must not move `version.json`.** That manifest is polled on the stable channel, so naming a pre-release there offers it to every install. CI enforces both directions: a prerelease `VERSION` must differ from the manifest value, and a stable `VERSION` must equal it.

`scripts/bump-version.sh` is the only thing that decides which files move, and it is the only thing that may edit them. Never hand-edit `VERSION` or `version.json` to make a build work — a bump whose second half was skipped leaves a feed entry advertising a release whose binary `make ipk-bins` cannot fetch.

`scripts/release.sh` chains bump → `changelog-merge` (when fragments are pending) → commit `chore: bump to <ver>` → tag → push, branch first and tag last. It refuses to run on uncommitted tracked changes, on an existing tag, and on a tag that does not exist upstream.

### B. Changelog is written by exactly one step

- **Per PR: write `.changes/<pr-number>-<slug>.md`.** Never edit `CHANGELOG.md`.
- **`CHANGELOG.md` is written by `make changelog-merge`, at release time.** A `CHANGELOG.md` hunk in a PR diff is a violation: move the entry into a fragment and revert the hunk.
- **The fragment model exists because a shared `## [Unreleased]` section cannot survive two concurrent PRs.** It is the most contested hunk in any repository, and GitHub's web merge button ignores `.gitattributes` merge drivers, so no setting merges them automatically. A per-PR fragment is a new unique file, so two concurrent PRs never share a line. `merge=union` is not the fix; it was tried and rejected upstream for exactly this reason.
- `internal/changelogfrag` assembles `CHANGELOG.md` plus every fragment. Fragments render newest-first by PR number, compared **numerically** (`219` sorts above `88`; a lexicographic sort puts `1000-` first and rewrites history). The package's tests read the repository's own `.changes/` and fail on a duplicated entry, so a copy lands in CI rather than in the release notes.
- The tag must be bracket-free: the release page's notes are extracted by awk-matching `## [<tag>]`.

`make changelog-merge` is the only step that writes `CHANGELOG.md`. A hand edit there is what re-introduces the merge conflicts the fragments replaced.

---

## 6. Definition of Done

A change is done when **all** of these hold:

- [ ] `go test ./...` green after the last edit — that includes `./internal/changelogfrag/`, whose duplicate-fragment guard reads the tree's own `.changes/`.
- [ ] `gofmt -l .` and `go vet ./...` clean.
- [ ] Touched an `openwrt/` package script → `scripts/python scripts/openwrt-shell-harness.py --src openwrt` green, and the case added/kept there.
- [ ] Touched the service start, feed lifecycle, firewall, upgrade, or removal → VM suite run (or the reason it was skipped stated).
- [ ] Touched `tools/ipkbuild/` → the archive layout, index/file agreement, mode-bit and no-CRLF assertions still hold, plus a new assertion for the new behavior.
- [ ] Touched a UCI option, a path, a helper, or a user-visible behavior → `docs/OPENWRT.md` updated in the same change.
- [ ] No `CHANGELOG.md` hunk: the entry lives in `.changes/<pr>-<slug>.md`, named after this PR.
- [ ] No new `go.mod` require; no new workflow step that cannot run in this job.
- [ ] `VERSION` and `version.json` still satisfy the gate (stable `VERSION` == manifest; prerelease `VERSION` != manifest) — run `make version` and read both lines.
- [ ] If the change corrects a divergence from upstream `openwrt/`, the PR says what upstream needs.

---

## 7. Known landmines

| Landmine | Why it bites | Guard |
|---|---|---|
| `web/` does not exist | A `cd web` step in CI fails the whole job; upstream's workflow has one, this repo must not | CI review; `ls web` returns nothing |
| No `VERSION` file | `cat VERSION` in a workflow, or the docs' local command, fails on a fresh clone | create it at release time, or drive `--version` from a tag |
| 18.06 userspace floor | `base64`/`pgrep`/GNU flags absent → helper fails at runtime on old routers | shell harness + VM boot of 18.06.9 |
| 32-bit arch mapped to a 64-bit asset | `arm_cortex-*` names were built from `linux-arm64`; `opkg` compares only `Architecture`, so the package installed and died at exec with `Exec format error` | `IPK_ARCHES` lists only 64-bit names; `validateBinaryForArch` refuses a class/machine mismatch; `TestRefusesPayloadForTheWrongArchitecture` |
| 32-bit target has no asset | `arm_cortex-*=linux-arm64` passes the asset guard (`linux-arm64` is published) and is caught only by `validateBinaryForArch`; `=linux-arm` fails the guard because no such asset exists. Upstream publishes `.ipk` files for these names, but not from this tree | `validateBinaryForArch`; `make ipk-bins` asset guard |
| mvebu/cortexa9 is a 32-bit name | the 18.06/19.07 rename (`arm_cortex-a9_vfpv3` vs `-d16`) no longer splits the build, because neither is packaged | docs/OPENWRT.md, Architectures |
| 25.12 ships apk, not opkg | an `.ipk` cannot be installed there at all; treating that as a failure hides a real regression on the releases that can | `openwrt-kiri-test.sh` checks for `opkg` and reports `SKIP` |
| 18.06 has no Docker Hub rootfs image | `openwrt/rootfs` starts at 21.02, so a kiri run that only pulls images silently loses the oldest target | the script imports the official `-rootfs.tar.gz` once and caches it |
| kiri rootfs has no `luci-base` | `opkg install luci-app-9router-go` fails on the dependency, not on the package | the script forces the dependency and asserts the Lua file lands |
| `OPKG` TLS dependencies | `libustream-*` and `ca-bundle` needed for the https feed; a minimal image has neither, and `opkg` prints `SSL support not available`, naming neither | `9router-go-feed add` checks before registering |
| Squashfs read-only | self-update over the package binary fails or corrupts the image | launcher/runtime-copy split; `runtime-version` record |
| `GOMEMLIMIT` parse | a malformed value is fatal at start; an oversized one is `fatal error: malformed GOMEMLIMIT` | guards in `9router-go.init` (numeric check + clamp to 1048576 MiB) |
| `RLIMIT_NOFILE` | Go reserves a huge address space, so an `RLIMIT_AS` kills the process at start with a small heap | soft+hard nofile, not `limits as=` |
| procd respawn covers exit only | respawn restarts a process that died; it does not restart one that is alive with a wedged listener | `9router-go-healthcheck` cron probe |
| `status` is not a registered rc.common action on 18.06/19.07 | the probe gate must treat help text as "cannot decide" and probe anyway, or a wedged gateway goes un-restarted | gate reads `status`, skips only an explicit stopped verdict |
| 32-bit MIPS | `modernc.org/sqlite` has no mips/mipsle port → the gateway cannot be built there at all | architecture table in `docs/OPENWRT.md` |
| `@VERSION@` placeholder leaking | control file, index, and `postinst` all derive from it; a leaked placeholder ships in the artifact | grep `@VERSION@` before shipping; `tools/ipkbuild` replaces it in `control.in`-derived scripts |
| `VERSION` and `version.json` drifting apart | `make ipk-bins` fetches one tag, the manifest advertises another; a feed entry can name a binary nobody published | the CI gate (stable must match, prerelease must differ); `scripts/bump-version.sh` is the only writer of both |
| A pre-release reaching `version.json` | that manifest is polled on the stable channel, so every install is offered the experimental build | `bump-version.sh` skips the manifest for a `-`-suffixed version; CI fails if a pre-release equals it |
| A PR editing `CHANGELOG.md` | re-creates the contested `[Unreleased]` hunk the fragments replaced, and two concurrent PRs stop merging | write `.changes/<pr>-<slug>.md`; the machine-checkable diff is `git diff --name-only | grep -x CHANGELOG.md` |
| Two fragments carrying the same entry | rendered twice in the assembled changelog, and the duplicate sorts first because its name is unnumbered | `internal/changelogfrag/fragments_test.go` reads the tree's own `.changes/` and fails on a duplicate |
| A tag with `[` or `]` in it | the release page's notes are extracted by awk on `/## \[<tag>\]/`, so the page silently falls back to raw commit subjects | `changelogfrag.Merge` rejects a bracketed tag |

### 7.1 Open defects found while writing this manual

These are reproduced facts, not speculation. Each is a divergence between what this repo claims and what it does.

| # | Defect | Evidence | Fix |
|---|---|---|---|
| 1 | **CI fails on every run.** `Build Web SPA` runs `cd web && bun install --frozen-lockfile && bun run build`; there is no `web/` in this repo | workflow run #46780124765, `cd: web: No such file or directory`, exit 1; `ls` of the tree has no `web/` | drop the Bun steps and the SPA build from `openwrt-vm-test.yml` — they belong to upstream's copy of that workflow |
| 2 | **`VERSION` is read but does not exist.** `docs/OPENWRT.md`'s local run command and the workflow's `VERSION="$(cat VERSION)"` both fail on a fresh clone | `git ls-tree main` has no `VERSION`; `cat VERSION` errors | create `VERSION` at release time, or drive `--version` from the tag everywhere |
| 3 | **`openwrt/control.in` was empty** in this repo while upstream's carries `Maintainer:` and `License:` — the package shipped with `readMetadata`'s defaults, losing the "no placeholder maintainer" guarantee `tools/ipkbuild` documents | `wc -c openwrt/control.in` = 0; upstream's = 493 bytes | **fixed in this change**: identity fields restored | 
| 4 | `docs/OPENWRT.md` documented `.github/workflows/opkg-feed.yml` and "the release workflow", which did not exist here | `ls .github/workflows` showed only `openwrt-vm-test.yml` | **fixed**: `build-ipk.yml` and `release.yml` ship; no feed is published (Pages was dropped on request) and the doc no longer claims one |

Defect 1 is why the required status check is red on `main` today. #1, #3 and #4 are fixed in this change; #2 is now covered by `VERSION` in the tree and by the doc rewording, but the file still has to be bumped at release time — that is a release-time step, not a code change.

---

## 8. Review checklist (for a PR touching this repo)

- [ ] No `cd web`, `bun`, `vite`, `svelte` anywhere in the diff.
- [ ] No new `go.mod` require; `go mod tidy` is a no-op.
- [ ] Every shipped script has LF endings and a 0755/0644 mode asserted by the ipkbuild table.
- [ ] A UCI option, a path, or a helper changed → `docs/OPENWRT.md` diff in the same PR.
- [ ] A behavior change has its assertion in `tools/ipkbuild/main_test.go`, the shell harness, or the VM walkthrough — whichever is the cheapest that can actually fail on the regression.
- [ ] The diff names which packaging script changed and why (§3: this repo is the sole owner since upstream #1776 removed its `openwrt/` tree — there is no upstreaming step).

---

## 9. Tooling notes observed in this repo

- No `make` in some local Windows environments: read the Makefile target and run the underlying command, or use `go run ./tools/ipkbuild …` / `go test ./tools/ipkbuild/` directly.
- Python suites are stdlib-only (`argparse`, `tempfile`, `subprocess`, `shutil`); run with `scripts/python`, no venv needed. That launcher probes `$PYTHON`, `python3`, `python`, `py` by executing `-V` and takes the first that answers, because a Store stub is on Windows PATH but runs nothing.
- `scripts/python -m py_compile` is the cheapest syntax gate for a `scripts/` edit before running either suite.
- The shell harness prints `SKIP` (exit 0) when no POSIX shell is on PATH; that is not a pass. Read the output.
- `upstream` asset URLs are `https://github.com/luqman-v1/9router-go/releases/download/v<VERSION>/9router-go-<GOOS>-<GOARCH>` — note the `dist/ipk-bin/linux-amd64`-style path in the Makefile maps to the *asset name*, not to a path in this repo.

---

*Grounding: every claim above was read from this repository's files and from `luqman-v1/9router-go`'s `AGENTS.md`, `openwrt/`, and `.github/workflows/` at the time of writing. Re-verify a line/version/step before relying on it.*