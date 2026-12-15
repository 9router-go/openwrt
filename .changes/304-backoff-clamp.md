### Fixed

- A clock step backwards could leave the probe suppressed for hours or days: the
  quiet window was honoured whenever `now` was below the stored expiry with no upper
  bound, and the marker is written as `now + BACKOFF*60` against the clock of the
  restart, so an NTP correction afterwards left an expiry far in the future and every
  probe exited 0 while a wedged gateway stayed wedged. The expiry is now clamped: a
  value past `now + BACKOFF*60` is reset and the probe runs. Covered by a new
  shell-harness case: RED before (a marker an hour past the window suppressed the
  probe), GREEN after (433/433).
