### Fixed

- `port` was clamped for syntax and range, but never for magnitude: `[`
  parses its operands as integers and fails a value too large to hold
  ("out of range") instead of answering, so a numeric option longer than an
  integer — a pasted 20-digit number from a restored config or the CLI —
  skipped the clamp entirely. `start_service` exported the unbindable value
  as `PORT` and wrote it into the firewall rule's `dest_port`, which is
  procd respawning a gateway that exits on every bind with nothing in logd
  naming the port, and the kernel rejecting an oversized `dest_port`, so
  the LAN rule is broken the same way. `9router-go-healthcheck` read the
  same option into the probe URL, so every probe failed and the watchdog
  restarted a healthy gateway every `healthcheck_threshold` minutes forever.
  Both readers now test the length before the value, exactly the way
  `mem_limit` and `nofile_limit` already do: any 6-digit number is already
  above 65535, so the length test keeps the parse safe and settles the
  range in one step.