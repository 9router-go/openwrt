# Changelog fragments

Adopted from upstream `luqman-v1/9router-go` (AGENTS.md §7.6). Each pull
request adds **one file here** instead of editing the top of `CHANGELOG.md`.

## Why

A shared `[Unreleased]` section is the most contested hunk in any repository:
two PRs landing in the same window collide there. This repo merges through
GitHub's web merge button, which ignores `.gitattributes` merge drivers, so no
setting makes them merge automatically. A per-PR fragment is a new unique file,
so two concurrent PRs never share a line and cannot conflict.

## How to write one

Name it `<pr-number>-<slug>.md`, e.g. `12-fix-ci-web-step.md`. Higher PR
numbers render first.

Write the entry exactly as it would have appeared under `## [Unreleased]` — a
`###` heading plus bullets covering what changed and why. No front matter, no
wrapping heading.

## At release time

File every fragment under a dated `## [TAG]` heading and empty this folder.
There is no `CHANGELOG.md` in this repository today; adding one is the reason
this directory exists, so that it is never grown by hand.