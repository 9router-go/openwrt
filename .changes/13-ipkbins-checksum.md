### Release assets are checksum-verified before packaging

`make ipk-bins` used to package whatever bytes `curl` wrote. `curl -fsSL`
fails on an HTTP error, not on a truncated body, so a partial download passed
the fetch, was made executable, and shipped a binary that died at exec with
no build error. The build now fetches the release's `SHA256SUMS.txt` and calls
`scripts/verify-release-checksums.sh` per asset; a mismatch names both sums
and fails the build.

The same check fixes the stale-cache bug behind it: the download cache is
keyed on the asset name only, so bumping `VERSION` repackaged the previous
release's cached binary under the new version's name. A cached copy that
fails verification is refetched once and then fails the build.