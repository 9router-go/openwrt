### Repository moved to the 9router-go organisation

The repository moved from `github.com/helmiau/9router-go-openwrt` to
`github.com/9router-go/openwrt`. The Go module path is now
`github.com/9router-go/openwrt`, which `cmd/changelog-merge/main.go` imports,
so the module line and that one import path change together — a rename of one
without the other would not compile.

The identity lines in `AGENTS.md`, the `README.md` title and the release URL
printed by `scripts/release.sh` now name the new repository. GitHub redirects
the old URL, so existing clones and workflows keep working; nothing in the
packaging, the ipk layout or the tests changed.