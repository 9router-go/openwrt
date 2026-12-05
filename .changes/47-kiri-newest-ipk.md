## Fixed

- `scripts/openwrt-kiri-test.sh` picked the first glob match for the packages it
  installs, so a `dist` directory holding two builds installed — and reported
  PASS for — the older one. It now picks the newest package of each shape and
  refuses to run when that package's version does not match `VERSION`, naming
  the mismatch instead of testing a stale artifact.
