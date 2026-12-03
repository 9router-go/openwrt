# Release assets upstream publishes

`make ipk-bins` turns each `IPK_ARCHES` entry's right-hand side into

```
https://github.com/luqman-v1/9router-go/releases/download/v$(VERSION)/9router-go-<suffix>
```

so **the suffix is a release asset name, not a `GOOS/GOARCH` pair.** A `linux/amd64`
builds a URL ending in `9router-go-linux/amd64`, which 404s.

The assets that exist under a `v<version>` tag, verified against
[v1.9.17](https://github.com/luqman-v1/9router-go/releases/tag/v1.9.17) and
v1.9.18-exp.6:

| Asset name | Package architectures that use it |
| --- | --- |
| `9router-go-linux-amd64` | `x86_64` |
| `9router-go-linux-arm64` | `aarch64_generic`, `aarch64_cortex-a53`, `aarch64_cortex-a72` |
| `9router-go-linux-amd64-noavx` | not packaged here; for x86-64 CPUs without AVX |

No `linux-arm` asset exists, so the 32-bit OpenWrt names (`arm_cortex-*`) are
absent from `IPK_ARCHES`: listing one would fail the asset guard, and
`tools/ipkbuild` additionally refuses a 32-bit architecture name carrying a
64-bit payload. The `.ipk` files for those names on upstream's own release are
built outside this tree; do not map them to `linux-arm64`.

No `linux-mipsle`/`linux-mips` asset exists either, and none can: the database
driver is pure Go and ships no mips/mipsle port (see
[OPENWRT.md](OPENWRT.md), *Architectures*).

## Re-verify before a release

```sh
gh release view v<version> --repo luqman-v1/9router-go --json assets \
  --jq '.assets[].name' | grep '^9router-go-'
```

`scripts/release.sh --dry-run` already refuses a tag whose release does not exist
upstream, which is the guard that keeps this list from going stale silently.