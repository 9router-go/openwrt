### Scheduled database backups with retention

The database on a router holds every provider connection, combo and API
key, and `9router-go-backup save` existed — but only ran when an operator
remembered it before a flash. `9router-go-backup scheduled` writes a
timestamped copy on a cron schedule and prunes it:

- `backup_schedule` (`off` by default, `daily`, `weekly`), `backup_time`
  (`HH:MM`, a malformed value falls back to `03:30`) and `backup_keep`
  (newest N, clamped to at least one) in `/etc/config/9router-go`.
- The init script owns the cron entry beside the health-check one:
  `sync_backup_cron <0|1>` rewrites the line instead of appending, and
  `prerm` removes it. The two cron owners share one write path, so the
  duplicate-entry bug the health check once had cannot come back.
- The scheduled copy goes through the same stop / carry-the-`-wal` /
  archive-the-uploads path `save` uses; the manual save target is never
  pruned.
- Off by default, because a router's flash is finite.