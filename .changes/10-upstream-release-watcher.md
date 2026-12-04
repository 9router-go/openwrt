### One issue while a stable or experimental release is not packaged

`.github/workflows/watch-upstream.yml` runs daily and keeps a single tracker
issue, edited in place, while this repository is behind on either channel:

- **stable** — the newest non-prerelease upstream tag compared with
  `version.json`, the stable channel. A prerelease never goes there; CI refuses
  it.
- **experimental** — the newest `-exp.N` upstream tag compared with `VERSION`,
  which names the release the packages are built from.

The issue is closed when both channels are current, so it exists only while
there is something to package. Each release is listed only after
`9router-go-linux-amd64` and `9router-go-linux-arm64` were fetched and confirmed
64-bit ELF: upstream announces a release before every asset has finished
uploading, and an issue naming a version `make ipk-bins` cannot fetch is worse
than none.

The watcher never writes `VERSION` or `version.json`, never tags and never
publishes — `scripts/release.sh` remains the only release path.
`bash scripts/upstream-release-check.sh --dry-run` prints what it would file.
