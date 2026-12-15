### Fixed

- The `enabled` gate's early return skipped `sync_cron` and `sync_backup_cron`, so a
  gateway disabled with `option enabled 0` kept both crontab entries: the health probe
  ran once a minute against a deliberately down service, and the scheduled backup
  kept rewriting `/etc/9router-go/backup` forever. The disabled branch now removes
  both entries (and warns when cron is absent) before returning. Covered by a new
  shell-harness case: RED before (both tagged lines still present), GREEN after
  (430/430), operator cron jobs untouched.