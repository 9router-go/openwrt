### Scheduled backups: a `backup_time` that is not exactly HH:MM falls back to 03:30 again

`backup_cron_line` in `9router-go.init` split the option on the first and
the last colon and guarded the two extracted fields, never the shape of
the value that produced them: a second colon sailed past both guards, so
`12:30:45` rendered the scheduled backup at 12:45, `12:` at 12:30 and
`9:30:00` at 09:00 — valid cron times, written silently, at an hour
nobody asked for, while the LuCI page refuses the same value and the
runtime's own fallback comment promises 03:30 for a malformed one. The
value's shape is checked first; anything that is not exactly HH:MM falls
back whole, the way the missing-colon case always did.