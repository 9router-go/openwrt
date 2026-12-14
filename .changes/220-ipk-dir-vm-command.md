### The VM command names the right ipk directory after `make ipk-all`

`make ipk` writes `dist/ipk/x86_64/`, which is what the documented QEMU command
passes, but `make ipk-all` writes `dist/ipk/<release>/x86_64/` (`IPK_OUT` gains
the release subdirectory when `OPENWRT_VERSION` is set). `docs/OPENWRT.md` now
tells the reader to pass `--ipk-dir dist/ipk/<release>/x86_64` after
`make ipk-all`, instead of failing with no packages found.