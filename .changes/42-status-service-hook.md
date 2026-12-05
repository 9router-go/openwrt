## Fixed

- The init script answered `status` from its own `status()` function, which
  rc.common never reaches on 21.02+ — it checks for a `status_service` hook and
  otherwise calls procd's `_procd_status`, which answers `running` for any
  instance ubus still knows, including one whose process has exited. The
  function is now named `status_service`, with `status` kept as the verb route
  for the releases whose rc.common has no hook. The healthcheck's stop-gate
  reads the same verdict, so a false `running` used to mean a restart in the
  middle of a backup copy.
