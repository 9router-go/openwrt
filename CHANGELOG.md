# Changelog

All notable changes to this repository are recorded here. Entries are written
as per-PR fragments under `.changes/` and folded into this file once, at release
time, by `make changelog-merge TAG=v<version>` — see
[.changes/README.md](.changes/README.md) for why.

The version line is the **gateway release** each packaging change targets, not a
version of this repository: `VERSION` and `version.json` name the
`luqman-v1/9router-go` tag whose binaries the packages ship.

## [v1.9.17] - 2026-12-02

### Build every OpenWrt release, not one arch list
The build assumed one architecture list for every release. OpenWrt renamed the
mvebu/cortexa9 target at 19.07: 18.06 reports `arm_cortex-a9_vfpv3`, 19.07 and
later report `arm_cortex-a9_vfpv3-d16`, and `opkg` matches `Architecture`
exactly. The old list carried only the 18.06 name, so a package for that target
could not install on anything newer.

`IPK_ARCHES` now derives from `OPENWRT_VERSION`: 18.06 gets the old name, every
later release the new one, and a build with no version emits both.
`make ipk-all` builds every release in `OPENWRT_VERSIONS` (18.06.9, 19.07.10,
21.02.7, 22.03.7, 23.05.6, 24.10.8) into `dist/ipk/<release>/`.

`.github/workflows/build-ipk.yml` runs one job per release, so the artifact for
each carries the arch set that release reports; `release.yml` merges them and the
shared arch directories collapse because the package bytes are identical there.
The kiri suite now defaults to all six releases, and 19.07.10 and 22.03.7 pass
the same install/health/reinstall/removal assertions as the rest.

### Build the packages in CI, test them locally with kiri
The packages were built only by hand. `.github/workflows/build-ipk.yml` now
builds one job per OpenWrt release on a push or PR to `main` (and on demand) and
uploads each release's tree as the `ipk-<release>` artifact, so a package can be
downloaded and
installed without a local Go toolchain. `release.yml` calls that same workflow
on a `v*` tag and attaches the result to the release, so the artifact a human
tests and the asset a release carries come from one build path.

`scripts/openwrt-kiri-test.sh` installs the built `.ipk` on real OpenWrt
userlands through [kiri](https://github.com/libracoder/kiri). procd is PID 1 in
the container, so the test covers postinst, the service start, `/health`, the
healthcheck cron line, a forced reinstall, the LuCI Lua tree and removal. It
runs 18.06.9, 19.07.10, 21.02.7, 22.03.7, 23.05.6 and 24.10.8 by default. 18.06
has no Docker Hub
rootfs image, so its official `-rootfs.tar.gz` is imported once; 25.12 and later
ship apk and are reported `SKIP` rather than failed.

No feed is published to GitHub Pages: the index is built and shipped with the
packages, and the packaged `9router-go-feed` helper still registers the upstream
feed.

The first CI run exposed a defect in the QEMU job's image cache: `actions/cache`
saved each image *after* the test had written to it, so the next run restored a
guest with the package already installed and its fresh-install assertions
failed. The boot now passes `-snapshot` (QEMU writes to a temporary overlay) and
the cache key is bumped to drop the polluted entries.

### The download cache is keyed on the asset, not the architecture

`ipk-bins` wrote each download to `dist/ipk-bin/<openwrt-arch>` and passed the
same string to `tools/ipkbuild` as the binary to pack. That worked while one
architecture mapped to one file; it breaks the moment two names share a binary,
which is what the corrected `IPK_ARCHES` default does — `aarch64_generic`,
`aarch64_cortex-a53` and `aarch64_cortex-a72` all name `linux-arm64`.

The failure named the file but not the cause:

```
ipkbuild: read binary linux-amd64: open linux-amd64: no such file or directory
```

`make ipk` looks for the value it was given, while the download had been written
under one architecture name.

The cache is now keyed on the asset name (`dist/ipk-bin/linux-amd64`,
`dist/ipk-bin/linux-arm64`), so one binary is downloaded once however many
architecture names point at it, and `IPK_ARCH_ARGS` rewrites the list
`tools/ipkbuild` receives to the real path of each file. A local path passed in
`IPK_ARCHES` already names its file and is passed through unchanged.

Verified: `x86_64=linux-amd64` plus three arm64 alias names produce four
packages from two downloads, and the arm64 packages contain an ARM aarch64
binary while the x86_64 one contains an x86-64 binary. The examples in
`docs/OPENWRT.md` and the CI job now pass `x86_64=linux-amd64`, not a path.

### A `#` inside a `make` recipe is executed, not a comment

The asset guard's explanation was written as `#` comment lines *inside* the
`ipk-bins` recipe. `make` hands every backslash-continued recipe line to the
shell verbatim, so those lines were executed: the build printed its own comment
as output and then failed on the first word. That is what the last CI run of
this PR showed (`# catch \`linux/amd64\` — a GOOS/GOARCH pair that has no asset …`
printed into the log, then exit 2).

The explanation now sits above the target, where `#` *is* a Makefile comment;
the guard's own error messages carry what an operator needs to see. The recipe
was audited for the same mistake elsewhere and is clean.

Guard re-verified against the real recipe text, 9 inputs: the three published
asset names and both accepted path forms pass; `linux/amd64`, `linux-arm`,
`linux-mipsle` and `linux/mipsle` are each rejected with the message naming the
asset-name-vs-`GOOS/GOARCH` contract.

### `ipk-bins` guard distinguishes an asset name from a path

The guard added in `3-release-asset-names.md` rejected
`x86_64=dist/ipk-bin/linux-amd64`, which is what the CI job passes. That was
correct to reject and my first explanation was wrong: I read it as a local path
override, but **nothing in this job builds that file.** This repository packages
a released binary and never compiles the gateway — the reason it exists as a
separate repository — so the value named a file that was never created, and the
fetch could only 404. The workflow's own comment claimed "the Makefile compiles
just the Go targets … one cross-build instead of four", which was false.

`ipk-bins` now sorts the value into three cases, with the reason in the message:

- `/*`, `dist/*`, `./*` → a local binary, which the caller must have built;
- `linux-amd64`, `linux-arm64`, `linux-amd64-noavx` → a published release asset;
- anything else with a slash → neither, and it says so;
- anything else → not a published asset, with the asset-name-vs-`GOOS/GOARCH`
  contract named.

The CI job passes `x86_64=linux-amd64`, the asset it actually downloads, and its
comment no longer describes a cross-build that never happens.

### `IPK_ARCHES` names release assets, not `GOOS/GOARCH` pairs

`IPK_ARCHES` mapped OpenWrt architecture names to values like `linux/amd64`, and
`make ipk-bins` puts that value straight into the release URL:

```
https://github.com/luqman-v1/9router-go/releases/download/v$(VERSION)/9router-go-<suffix>
```

There is no asset named `9router-go-linux/amd64`. Upstream publishes
`9router-go-linux-amd64`, `9router-go-linux-arm64` and
`9router-go-linux-amd64-noavx`, so every download 404'd — including the one in
the default list, which is why this only surfaced on the first CI run of a PR
branch and not in a maintainer's local build.

Two defaults were also unbuildable and are gone: `linux/arm` has no release asset
at all, and `linux/mipsle` cannot exist, because the database driver is pure Go
and ships no mips/mipsle port (documented in `docs/OPENWRT.md`, *Architectures*).
A target whose asset is missing fails the whole `make ipk` run rather than
skipping one package, so neither could be advertised here.

`ipk-bins` now refuses a suffix that is not one of the three published asset
names, naming the contract instead of leaving a 404 to be interpreted.

**`docs/RELEASE-ASSETS.md` (new)** records the fetchable list with the command
that re-verifies it against a tag, and
`TestReleaseAssetNamesDocumentsTheContract` fails if a `GOOS/GOARCH`-shaped
suffix is reintroduced or the list stops naming the two assets the default build
downloads. It reads a file rather than the network, because a packaging PR's CI
must not depend on upstream being reachable.

Verified: all three suffixes return HTTP 200 for the pinned `1.9.18-exp.6`, and
`go test ./...` is green.

### `make` reads the `VERSION` file before `git describe`

`VERSION` was `?= $(shell git describe --tags --always)`, so on a checkout
without a tag — a pull request branch, a fresh clone — Makefile degraded to the
**commit SHA** and `make ipk-bins` turned that value straight into a release URL:

```
https://github.com/luqman-v1/9router-go/releases/download/v$(VERSION)/9router-go-<goos>-<goarch>
```

A SHA there is a 404 that names neither the wrong file nor the fetch it came
from, which is how it read on the first run of this PR:
`failed to download v66b9010 for dist/ipk-bin/linux-amd64`.

The precedence is now the deliberate order the `VERSION` file was added for:
the file wins, `git describe` is the fallback for a tree without one, and
`VERSION=` on the command line still overrides both to reproduce an older
release. `ipk-bins` also refuses a value containing `/`, `:` or whitespace, and
refuses one that looks like a SHA on a tree with no `VERSION` file, naming the
404 instead of leaving the reader to guess.

Verified on this PR branch: `VERSION` resolves to `1.9.18-exp.6` (pinned), not
`00643a3` (the SHA that failed), and
`releases/tags/v1.9.18-exp.6` exists upstream with the `9router-go-linux-amd64`
asset this build fetches.

### Versioning and changelog system, ported from upstream

- **`internal/changelogfrag/` (new).** The `.changes/` fragment model now has the
  code that defines it: `Assemble` renders `CHANGELOG.md` plus every pending
  fragment, newest-first by PR number compared **numerically** (`219` above
  `88`; a lexicographic sort puts `1000-` first and rewrites history); `Merge` /
  `ApplyMerge` fold pending fragments into `CHANGELOG.md` under `## [<tag>] - <date>`,
  drop the emptied `[Unreleased]` section, and empty the folder. Both files were
  verified against upstream's semantics, and the tests ported with them include
  the guards that exist because those exact bugs shipped: a quoted `## [Unreleased]`
  mention must not be mistaken for the section, a second release must not drop
  the `# Changelog` title, and a PR number must not sort lexicographically.
  `fragments_test.go` also reads this repository's own `.changes/` and fails on a
  duplicated entry, so a copy is caught in CI rather than in the release notes.
- **`cmd/changelog-merge/` + `make changelog-merge TAG=…` (new).** The only step
  besides `release.sh` that writes `CHANGELOG.md`. `--dry-run` previews without
  touching anything; verified end-to-end — a fragment is filed under the tag,
  `[Unreleased]` is dropped, `.changes/` is emptied with `README.md` kept, and a
  bracket-carrying or empty tag and an empty fragment folder each fail loudly
  instead of stamping a release heading.
- **`CHANGELOG.md` (new).** Written by `make changelog-merge` and nothing else.
  A `CHANGELOG.md` hunk in a PR diff is a violation: the reason a shared
  `## [Unreleased]` section is forbidden is that it is the most contested hunk in
  any repository, and GitHub's web merge button ignores `.gitattributes` merge
  drivers, so two PRs landing in the same window cannot merge it automatically.
  A per-PR fragment is a new unique file, so they never share a line.
- **`version.json` (new).** The newest **stable** gateway release on the stable
  channel, kept deliberately separate from `VERSION` (the release the packages
  name): `make ipk-bins` downloads `v$(VERSION)`, so a package and a feed entry
  always name a binary a user can actually fetch — which only holds while the
  two are in step.
- **`scripts/bump-version.sh`, `scripts/release.sh` (new), `make version`.** The
  single writers of the two version files and the one-command release path.
  An experimental bump moves `VERSION` only — that manifest is polled on the
  stable channel, so naming a pre-release there would offer it to every install.
  Both paths verified: `1.9.19-exp.1` left the manifest on `1.9.17`, a stable
  `1.9.20` moved both, and `release.sh --dry-run` refuses to proceed on
  uncommitted tracked changes, an existing tag, or a tag that does not exist
  upstream. `release.sh` runs `sed`, never `python3`: `command -v python3`
  succeeds on Windows for the Microsoft Store app-execution stub, which then
  exits non-zero without running anything and aborted the bump under `set -e`
  after `VERSION` had already been rewritten.
- **CI.** The scope step now also runs on `internal/changelogfrag/`,
  `cmd/changelog-merge/`, `version.json`, `scripts/bump-version.sh`,
  `scripts/release.sh`, `.changes/` and `CHANGELOG.md`. A `Check VERSION and
  version.json agree` step enforces both directions of the version gate: a stable
  `VERSION` must equal the manifest, and a prerelease must differ from it.
- **Docs.** `docs/OPENWRT.md` gains Versioning and Changelog sections; `AGENTS.md`
  §5 defines the two-version-file contract and the fragment rule, and the file
  map, landmine table and Definition of Done carry the new paths.

### Adopt upstream AGENTS.md rules; fix the red CI

- **`AGENTS.md` (new).** Manual for this repository, written from its own files
  rather than copied from upstream's: scope boundary (this repo *packages* the
  gateway, it never builds it), the 18.06 userspace floor, the
  binary/runtime-copy split, the `sysupgrade` keep set, a file-risk table,
  Golden Rules (MUST / MUST NOT), Definition of Done, a landmine table, and an
  explicit review checklist. It records which upstream sections apply
  (§4, §4.F, §4.G, §7, §8) and which do not (§1 references, §3 provider
  isolation, §5 Svelte, §6 dashboard/SPA).
- **`openwrt-vm-test.yml`: removed the web build.** The job ran
  `cd web && bun install --frozen-lockfile && bun run build`; there is no `web/`
  tree in this repository, so every run failed at that step (run #46780124765,
  `cd: web: No such file or directory`). The step was inherited from upstream's
  copy of the same workflow, which builds the gateway — this repo only packages
  its release artifacts. Added a fast `gofmt`/`go vet` gate before the
  25-minute VM boot so an unformatted or non-compiling `tools/ipkbuild` edit
  fails in seconds.
- **`openwrt/control.in`: restored the identity fields.** The file was empty, so
  both packages shipped with `readMetadata`'s defaults and the "no placeholder
  maintainer" guarantee `tools/ipkbuild` documents was not actually held.
  `TestControlIdentityFields` reads the shipped control file and fails if the
  fields are lost; verified failing with the template emptied and passing with
  it restored.
- **`VERSION` (new).** `docs/OPENWRT.md` and the workflow both read a `VERSION`
  file that did not exist in the tree, so a fresh clone could not run either
  documented command. It now carries the gateway release the packages name
  (`1.9.18-exp.6`, the current experimental pre-release; `make ipk-bins`
  downloads its `9router-go-linux-<arch>` assets).
- **`.changes/` + this note.** Adopted upstream's changelog-fragment model.
- **Docs.** `docs/OPENWRT.md` no longer documents `.github/workflows/
  opkg-feed.yml` or "the release workflow", which do not exist here; the local
  VM run command explains what `--version` means. `README.md` links `AGENTS.md`.
