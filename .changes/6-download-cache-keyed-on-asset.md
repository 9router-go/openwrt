### The download cache is keyed on the asset, not the architecture

`ipk-bins` wrote each download to `dist/ipk-bin/<openwrt-arch>` and passed the
same string to `tools/ipkbuild` as the binary to pack. That worked while one
architecture mapped to one file; it breaks the moment two names share a binary,
which is what the corrected `IPK_ARCHES` default does — `aarch64_generic`,
`aarch64_cortex-a53` and `aarch64_cortex-a72` all name `linux-arm64`.

The failure named the file but not the cause:

```
ipkbuild: read binary linux-amd64: open linux-amd64: no such file or directory
```

`make ipk` looks for the value it was given, while the download had been written
under one architecture name.

The cache is now keyed on the asset name (`dist/ipk-bin/linux-amd64`,
`dist/ipk-bin/linux-arm64`), so one binary is downloaded once however many
architecture names point at it, and `IPK_ARCH_ARGS` rewrites the list
`tools/ipkbuild` receives to the real path of each file. A local path passed in
`IPK_ARCHES` already names its file and is passed through unchanged.

Verified: `x86_64=linux-amd64` plus three arm64 alias names produce four
packages from two downloads, and the arm64 packages contain an ARM aarch64
binary while the x86_64 one contains an x86-64 binary. The examples in
`docs/OPENWRT.md` and the CI job now pass `x86_64=linux-amd64`, not a path.