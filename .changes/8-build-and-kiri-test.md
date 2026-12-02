### Build the packages in CI, test them locally with kiri
The packages were built only by hand. `.github/workflows/build-ipk.yml` now
builds every architecture on a push or PR to `main` (and on demand) and uploads
`dist/ipk` as the `ipk-packages` artifact, so a package can be downloaded and
installed without a local Go toolchain. `release.yml` calls that same workflow
on a `v*` tag and attaches the result to the release, so the artifact a human
tests and the asset a release carries come from one build path.

`scripts/openwrt-kiri-test.sh` installs the built `.ipk` on real OpenWrt
userlands through [kiri](https://github.com/libracoder/kiri). procd is PID 1 in
the container, so the test covers postinst, the service start, `/health`, the
healthcheck cron line, a forced reinstall, the LuCI Lua tree and removal. It
runs 18.06.9, 21.02.7, 23.05.6 and 24.10.8 by default. 18.06 has no Docker Hub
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
