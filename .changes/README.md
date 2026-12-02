# Changelog fragments

Adopted from upstream `luqman-v1/9router-go` (AGENTS.md §7.6). Each pull
request adds **one file here** instead of editing the top of `CHANGELOG.md`.

## Why

A shared `[Unreleased]` section is the most contested hunk in any repository:
two PRs landing in the same window collide there. This repo merges through
GitHub's web merge button, which ignores `.gitattributes` merge drivers, so no
setting makes them merge automatically. A per-PR fragment is a new unique file,
so two concurrent PRs never share a line and cannot conflict. `merge=union` is
not the fix; it was tried and rejected upstream for that reason.

## How to write one

Name it `<pr-number>-<slug>.md`, e.g. `12-fix-ci-web-step.md`. Higher PR
numbers render first, compared **numerically** — `219` goes above `88`, and the
name's digits are what orders the entry, not the file's timestamp.

Write the entry exactly as it would have appeared under `## [Unreleased]` — a
`###` heading plus bullets covering what changed and why. No front matter, no
wrapping heading.

Do not copy another entry's body: the duplicate renders twice and appears first,
because its name carries no number. `go test ./internal/changelogfrag/` reads
this directory and fails on one.

## How it reaches the reader

`internal/changelogfrag` assembles `CHANGELOG.md` plus every fragment, so a
merged entry is visible before it ships a release. Fragments render newest-first
by PR number, numerically.

## At release time

```sh
./scripts/release.sh --dry-run 1.9.11   # preflight and plan, changes nothing
./scripts/release.sh 1.9.11             # bump + fold + commit + tag + push
# or by hand:
make changelog-merge TAG=v1.9.11
```

That files every fragment under `## [v1.9.11] - <date>`, drops the emptied
`[Unreleased]` section, and empties this folder. `CHANGELOG.md` is written by
that one step and by nothing else — a `CHANGELOG.md` hunk in a PR diff is a
violation: move the entry into a fragment and revert the hunk.