### ci: release on the gateway's dispatch instead of only on a hand-cut tag

`release.yml` could only publish packages for a tag created by hand, so a gateway
release sat un-packaged until somebody ran `./scripts/release.sh`. A release user
could already install from the gateway's own binaries, with no `.ipk` for it.

`.github/workflows/gateway-release.yml` answers the gateway's
`repository_dispatch: gateway-release` (sent once that release's assets are up)
and runs the same script a maintainer runs: `./scripts/release.sh --yes <tag>`,
which bumps `VERSION` (and `version.json` on a stable tag only), folds the
pending fragments, commits, tags, and pushes branch-then-tag. The tag push cannot
start `release.yml` — a `GITHUB_TOKEN` push creates no workflow run — so the
build is dispatched explicitly on the new tag.

What it refuses, and why:

- a dispatch with no tag, a malformed tag, or a `channel` that disagrees with the
  tag, because publishing the other channel under one tag makes the updater's
  channel filter read the release backwards;
- a tag older than `VERSION`, so a slow or retried dispatch cannot move the feed
  backwards;
- a gateway release missing either packaged binary, because the packages name
  `v$(VERSION)` assets and would 404 on install;
- an already-published release, because a rerun would overwrite its assets with
  a partial set.

`release.sh` remains the only writer of `VERSION`/`version.json` and the only
creator of a release tag; AGENTS.md §2 now says so explicitly for the CI path.
