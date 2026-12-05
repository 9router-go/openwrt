## Changed

- `tools/ipkbuild` gzipped the main package's ~50 MB payload once per
  architecture name, although the payload is the same bytes for every name that
  points at one binary. The tarball is now memoised per binary path and reused;
  a four-arch build does one gzip per distinct binary. Measured on this host:
  the tool's own CPU for a four-arch build fell from 1.06 s to 0.76 s, and the
  produced artifacts are byte-identical.
