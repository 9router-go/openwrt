# 9router-go/openwrt

OpenWrt packaging for [9router-go](https://github.com/luqman-v1/9router-go):
the `.ipk` packages, a `Packages` index for self-hosted feeds, and the VM suite
that installs them on a real 18.06.9 and 23.05.5 image.

## What is here

| | |
|---|---|
| `openwrt/*.init` `openwrt/*.config` `openwrt/control.in` `openwrt/postinst` `openwrt/prerm` | the package itself — `procd` service, UCI defaults, install/remove logic |
| `openwrt/luci-app-9router-go/` | the LuCI page and its ACL |
| `tools/ipkbuild/` | builds both `.ipk` files and the `Packages` index, in pure Go |
| `scripts/openwrt-vm-test.py` | boots the images in QEMU and walks the package lifecycle |
| `scripts/openwrt-shell-harness.py` | checks the shell logic without a VM |
| `.github/workflows/openwrt-vm-test.yml` | runs both suites on every pull request |
| `.github/workflows/build-ipk.yml` | builds every architecture and uploads the packages as an artifact |
| `.github/workflows/release.yml` | on a `v*` tag, calls the build and attaches the packages to the release |
| `.github/workflows/gateway-release.yml` | on a `gateway-release` repository dispatch from the gateway, replays `./scripts/release.sh` (bump, fold, commit, tag, push) and dispatches `release.yml` for that tag |
| `.github/workflows/watch-upstream.yml` | daily: one issue while the newest stable (`version.json`) or experimental (`VERSION`) release is not packaged yet; never bumps or tags |
| `scripts/openwrt-kiri-test.sh` | installs the built packages on 18.06.9, 19.07.10, 21.02.7, 22.03.7, 23.05.6 and 24.10.8 through kiri (the same set as `OPENWRT_VERSIONS`) |
| `docs/OPENWRT.md` | packaging layout, install paths, and the support matrix |

## Building

```sh
make ipk                       # every architecture into dist/ipk/
make ipk-all                   # every OpenWrt release into dist/ipk/<release>/
make ipk IPK_ARCHES='x86_64=linux-amd64'
make test
```

The Go binary is **not** built here: `make ipk-bins` downloads it from a
`9router-go` release, so a package and a feed entry always name a binary a user
can actually fetch. That is the whole reason this is a separate repository.

## Verifying a package

```sh
scripts/python scripts/openwrt-vm-test.py --help
scripts/python scripts/openwrt-shell-harness.py --src openwrt
scripts/openwrt-kiri-test.sh --help
```

`scripts/python` picks a Python that actually runs. On Windows `python3` and
`python` on PATH may be Microsoft Store stubs, which exit non-zero without
executing anything; the launcher runs a Python-3 version gate
(`sys.version_info >= (3, 8)`) on each candidate and uses the first that
passes, or exits 127 naming the four candidates.

Both Python suites run offline except for the two official OpenWrt images the
VM suite boots. The kiri suite needs `kiri` on `PATH` and pulls the rootfs
images it boots.

## Working on this repo

Read [AGENTS.md](AGENTS.md) before changing anything: it holds the rules that
keep this package correct — the 18.06 userspace floor, the binary/runtime-copy
split, the sysupgrade keep set, what must never be built here — plus the open
defects and the review checklist.
