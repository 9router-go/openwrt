### The kiri SKIP row names when it is reachable

The release table showed `25.12 and later | SKIP` unconditionally, but the
default `VERSIONS` list in `scripts/openwrt-kiri-test.sh` stops at `24.10.8` —
only passing a newer release with `--versions` reaches a SKIP. The row now says
so.