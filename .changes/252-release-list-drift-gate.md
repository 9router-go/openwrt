### The release matrix and `OPENWRT_VERSIONS` cannot drift apart

The supported release list existed twice — the hard-coded `matrix: openwrt:` block in
`.github/workflows/build-ipk.yml` and `OPENWRT_VERSIONS` in the `Makefile` — with
nothing comparing them, so a release added to one list left `make ipk-all` and CI
building different sets with every gate green. A new test reads both lists and fails in
both directions, naming the list a gained release is missing from.