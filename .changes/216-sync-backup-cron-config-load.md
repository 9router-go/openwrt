### fix(init): load the config before sync_backup_cron reads it

`sync_backup_cron` is dispatched by rc.common as an `EXTRA_COMMANDS` verb, and
rc.common never runs `config_load` for such a verb — only `start_service` did.
The two `config_get` reads therefore answered their defaults (`off`, `03:30`)
on a box configured `daily`/`weekly`, so `9router-go sync_backup_cron 1` removed
the scheduled-backup cron entry. postinst calls it before start, so every install
and upgrade deleted the entry and then re-created it — two crontab rewrites and
two cron restarts each time. The verb now runs `config_load "$NAME"` first, so it
reads the schedule wherever it is dispatched from. The shell harness's
`config_load` stub became faithful for the same reason: a no-op there let every
read answer its default, so the shipped verb passed 13 cases it should have
failed.