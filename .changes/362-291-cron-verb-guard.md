### A cron verb with no state no longer uninstalls the watchdog

rc.common dispatches an EXTRA_COMMANDS verb by shifting the command name
away, so `9router-go sync_cron` delivers `$1=''` and `sync_cron on`
delivers 'on'. `cron_set` installs on exactly '1' and removes on
everything else, so both spellings deleted the health-check cron line,
exited 0 and printed nothing — a silent watchdog uninstall. The same held
for the scheduled-backup entry on `sync_backup_cron`.

Both verbs now guard the state: `0|1` pass, anything else prints the usage
and returns 1 without touching the crontab. Harness cases dispatch each
verb the way rc.common does — name shifted away, so the requested state
lands in `$1` — for the empty, spelled, absent and junk spellings, and pin
that `0` and `1` still install and remove.