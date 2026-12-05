## fix(backup): two overlapping backups corrupt each other's output (Closes #36)

The cron job, the LuCI **Backup now** button and a manual `save` all reach
`copy_state` with no lock, so two runs on one target write the same file while
one deletes the other's carried `-wal` — a committed transaction dropped from
the backup that reported success. An atomic `mkdir` lock records its holder's
pid and is released on exit; a stale holder is stolen, so the router never needs
a lock removed by hand. Harness 141→143, RED on the unpatched script.