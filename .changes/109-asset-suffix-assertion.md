### The release-asset test asserted its own literals, not the Makefile

`TestReleaseAssetNamesDocumentsTheContract` was the only test standing between
the build and a `GOOS/GOARCH`-shaped `IPK_ARCHES` suffix, and it could never
fail: the loop iterated three constants it carried with itself. The suffix it
was written to catch was always a Makefile value — `x86_64=linux/amd64`, which
404'd the first PR-branch CI run because the asset is `9router-go-linux-amd64`.
The assertion now reads `IPK_ARCHES` from the Makefile, keeps the recipe's
local-path carve-out (`/*`, `dist/*`, `./*`), and adds the other edge: a suffix
the release does not publish fails against the fetchable list in
`docs/RELEASE-ASSETS.md`.