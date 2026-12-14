### The VM suite's `--version` is not make's `VERSION`

`docs/OPENWRT.md` discussed `VERSION=1.9.18-exp.6 make ipk` and the `VERSION`
file inside a passage about the VM suite's `--version` flag, so the two names
read as one variable. The passage now states that `VERSION=<release> make ipk`
selects the gateway release and `--version` on the VM suite names the release
the packages carry — the two must match the same `v<version>` tag.