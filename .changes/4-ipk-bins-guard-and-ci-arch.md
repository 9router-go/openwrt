### `ipk-bins` guard distinguishes an asset name from a path

The guard added in `3-release-asset-names.md` rejected
`x86_64=dist/ipk-bin/linux-amd64`, which is what the CI job passes. That was
correct to reject and my first explanation was wrong: I read it as a local path
override, but **nothing in this job builds that file.** This repository packages
a released binary and never compiles the gateway — the reason it exists as a
separate repository — so the value named a file that was never created, and the
fetch could only 404. The workflow's own comment claimed "the Makefile compiles
just the Go targets … one cross-build instead of four", which was false.

`ipk-bins` now sorts the value into three cases, with the reason in the message:

- `/*`, `dist/*`, `./*` → a local binary, which the caller must have built;
- `linux-amd64`, `linux-arm64`, `linux-amd64-noavx` → a published release asset;
- anything else with a slash → neither, and it says so;
- anything else → not a published asset, with the asset-name-vs-`GOOS/GOARCH`
  contract named.

The CI job passes `x86_64=linux-amd64`, the asset it actually downloads, and its
comment no longer describes a cross-build that never happens.