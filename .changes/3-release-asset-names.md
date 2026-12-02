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