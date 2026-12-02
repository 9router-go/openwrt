### Build every OpenWrt release, not one arch list
The build assumed one architecture list for every release. OpenWrt renamed the
mvebu/cortexa9 target at 19.07: 18.06 reports `arm_cortex-a9_vfpv3`, 19.07 and
later report `arm_cortex-a9_vfpv3-d16`, and `opkg` matches `Architecture`
exactly. The old list carried only the 18.06 name, so a package for that target
could not install on anything newer.

`IPK_ARCHES` now derives from `OPENWRT_VERSION`: 18.06 gets the old name, every
later release the new one, and a build with no version emits both.
`make ipk-all` builds every release in `OPENWRT_VERSIONS` (18.06.9, 19.07.10,
21.02.7, 22.03.7, 23.05.6, 24.10.8) into `dist/ipk/<release>/`.

`.github/workflows/build-ipk.yml` runs one job per release, so the artifact for
each carries the arch set that release reports; `release.yml` merges them and the
shared arch directories collapse because the package bytes are identical there.
The kiri suite now defaults to all six releases, and 19.07.10 and 22.03.7 pass
the same install/health/reinstall/removal assertions as the rest.
