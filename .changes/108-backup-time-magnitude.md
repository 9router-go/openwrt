### A numeric `backup_time` longer than the shell can parse no longer reaches the crontab

`backup_cron_line` in the procd init script clamped the `backup_time`
fields with bare range tests (`[ "$hh" -gt 23 ]`). The digit guard passed a
20-digit field - a stuck key in backup_time - and `[` fails a value it
cannot parse ("integer expected") instead of answering, so the clamp never
ran: the raw field was written into `/etc/crontabs/root`, where cron cannot
parse the line, and the scheduled backup never ran while every start
reported success. The two reads now bound the field's length before the
range test (a usable HH/MM field is at most two digits), the same
magnitude guard `mem_limit` and `nofile_limit` carry, so the documented
03:30 fallback wins for every value the shell cannot compare. The shell
harness drives the shipped `sync_backup_cron` verb with an oversized hour
and an oversized minute and pins both the fallback line and a clean
stderr.