### fix(healthcheck): the all-hex IPv4-mapped host probed a host fragment, not the address

- The probe's URL case took the IPv4-mapped branch on the assumption that the
  host value ends in a dotted quad, so `${host##*:}` read the address out of
  the last field. The same mapped address written all in hex
  (`::ffff:c0a8:101` for `::ffff:192.168.1.1`) carries no dot, and the last
  field is then one group of the address: the probe URL became
  `http://101:20130/health`, a host nothing serves.
- The init script's host guard accepts that spelling, so `HOST` was exported
  and the gateway bound 192.168.1.1 while every probe failed, the counter
  reached the threshold, and the watchdog restarted a healthy gateway every
  `healthcheck_threshold` minutes forever.
- The mapped branch now requires the dotted quad it was written for. A mapped
  spelling with no quad is an IPv6 literal like any other and gets the
  bracketed URL that names the address the gateway binds; the dotted-quad
  mapped forms keep the plain-IPv4 URL they always had.
- The shell harness proves it: four new cases fail against the unfixed script
  with the broken URLs (`http://101:20130/health`, `http://0001:20130/health`)
  and pass with the fix. `docs/OPENWRT.md` names both probe spellings.