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