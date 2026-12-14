### fix(init): keep root's crontab 0600 when cron_set stages a new table

`/etc/crontabs/root` is written 0600 by `crontab` itself, and it holds every
job's argv — a scheduled-backup line carries the helper's path and whatever
tokens an operator put in its arguments. `cron_set` staged the new table with
`: > $tmp` under the inherited process umask (0644) and renamed it over the
operator's crontab, so the first sync widened the whole table to world-readable.
`cron_set` now sets `umask 077` before it stages, and a shell-harness case pins
the mode across two syncs of an 0600 crontab.