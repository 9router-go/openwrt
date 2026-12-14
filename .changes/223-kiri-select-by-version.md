### Fixed

- kiri test suite selects the package `VERSION` names instead of the
  lexicographically last glob match, so a dist directory holding
  `exp.9` and `exp.10` no longer tests the older build and reports PASS
  for it. `scripts/openwrt-kiri-test.sh`