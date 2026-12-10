### Scheduled backups: a `backup_time` with a lone zero no longer loses a cron field

`backup_cron_line` in `9router-go.init` dropped the leading zero of
`backup_time`'s two fields with a plain parameter expansion, which also
eats a lone `0`: `0:0` (midnight), `0:30` and `10:0` are spellings the
parser accepts, but the zero rendered empty and the cron entry was
written with no minute, no hour, or both — a line cron cannot parse, so
the scheduled backup silently never ran while every start reported
success and the page kept showing the time the operator typed.

The two field strips now carry the length guard every other numeric strip
in the package (`port`, `mem_limit`, `nofile_limit`, `backup_keep`, the
health check's threshold, timeout and backoff) already carries: `0:0`
renders `0 0 * * *`, `0:30` renders `30 0 * * *`, and `10:0` renders
`0 10 * * *`. The two-digit spellings an operator usually types
(`03:30`, `23:59`, `00:00`) render exactly as before.