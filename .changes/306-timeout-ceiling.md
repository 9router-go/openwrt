### Fixed

- `healthcheck_timeout=99999` was accepted: the magnitude bound only rejects
  six-or-more digits, so the value passed into `wget -T`, and because busybox crond
  runs its jobs one at a time a single stuck probe blocked the scheduled backup
  behind it for up to 27 hours. The probe deadline is now bounded to the cron
  interval: a value over 60 uses 60. Covered by a new shell-harness case: RED before
  (`-T 99999` in the recorded argv), GREEN after (434/434).
