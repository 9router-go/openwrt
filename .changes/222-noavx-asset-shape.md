### The architecture matrix names three asset shapes

`docs/OPENWRT.md` said every OpenWrt architecture name is served by one of "those
two" release-asset shapes, while the Makefile's asset guard accepts three
(`linux-amd64`, `linux-arm64`, `linux-amd64-noavx`) and the same sentence named
`linux-amd64-noavx` as unselectable. The paragraph now lists the three shapes
the guard accepts, keeps `linux-amd64-noavx` out of the default `IPK_ARCHES`,
and closes with "one of those three".