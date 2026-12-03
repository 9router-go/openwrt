### Packages are built only for architectures their binary can run on

`make ipk` mapped the 32-bit OpenWrt names `arm_cortex-a7_neon-vfpv4`,
`arm_cortex-a9_vfpv3` and `arm_cortex-a9_vfpv3-d16` onto the `linux-arm64`
release asset. `opkg` compares only the package's `Architecture` field, so it
installed the package on those routers and the gateway then died at exec with
`Exec format error` — an install that could never start.

- `IPK_ARCHES` now lists only the architectures a published 64-bit asset
  serves: `x86_64` and the `aarch64_*` names. The 32-bit `arm_cortex-*` names
  return when upstream publishes a 32-bit ARM asset (`linux-arm`); there is
  none today.
- `tools/ipkbuild` reads the ELF header of every payload and refuses a
  class/machine mismatch with the architecture it is packaged under, so a
  32-bit name can never silently pick up a 64-bit binary again.
  `TestRefusesPayloadForTheWrongArchitecture` pins both directions.
- `docs/OPENWRT.md` and `docs/RELEASE-ASSETS.md` stop advertising the names
  this tree cannot build (`arm_cortex-*`, `i386_pentium4`), and point those
  devices at upstream's release page, which carries native 32-bit `.ipk` files
  packaged by upstream itself.
