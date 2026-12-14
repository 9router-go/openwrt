### Fixed

- `docs/OPENWRT.md` claimed procd "respawns a crashed process up to 5 times per
  hour and then stops trying", while the init script ships
  `procd_set_param respawn 3600 5` — the two-argument form, because the third
  `retry` argument only exists in procd builds from 19.07 onward — so a binary that
  cannot start is restarted every 5 seconds for as long as the service is enabled.
  The doc now names the shipped parameter and what it means. Covered by a Go
  ratchet: RED before (the doc claimed the give-up and named neither the interval
  nor the call), GREEN after.
