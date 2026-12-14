### Added

- The shell harness now pins the LuCI session secret's untouched-Save
  guard: an empty `jwt_secret` submission leaves the stored secret intact
  and a typed value still replaces it. The Go test's comment claimed this
  guard was pinned, but nothing asserted it — deleting the guard blanked
  the secret on every Save with both suites green.
  `scripts/openwrt-shell-harness.py`