### fix(healthcheck): the watchdog's magnitudes are bounded before the probe reads them

- `healthcheck_threshold` with a value no POSIX shell can parse (a 20-digit
  option) made `[ "$fails" -ge "$THRESHOLD" ]` answer with an error instead of
  an answer, so the restart never fired: a wedged gateway stayed wedged
  forever and cron mailed `[: …: integer expected` to root every minute.
- `healthcheck_timeout` was handed to `wget -T`, and busybox wget refuses a
  value it cannot parse (`wget: invalid number`) with a non-zero exit, so every
  probe of a healthy gateway counted as a failure and the watchdog restarted it
  every `healthcheck_threshold` minutes.
- `healthcheck_backoff` had the same failing test in both arms, so an oversized
  value left the quiet window unarmed and the restart churn going.
- Each field is now bounded to the widest number that still means anything and
  falls back to its own default, the shape `port`, `mem_limit`, `nofile_limit`,
  `backup_time` and `backup_keep` already carry.
- Five harness cases pin the new behaviour; four of them fail against the
  unfixed script with the shell's own error text and the unnormalised probe
  URL.