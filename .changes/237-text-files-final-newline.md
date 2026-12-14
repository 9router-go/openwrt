### Fixed

- `VERSION`, `openwrt/control.in` and `version.json` now end with exactly
  one newline, and `bump-version.sh` writes `VERSION` with
  `printf '%s\n'` instead of `echo -n`, so a one-line hand append to
  control.in can no longer produce `License: MITMaintainer: …`. A
  table-driven ratchet over the repo's text files keeps it.