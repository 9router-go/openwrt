## Fixed

- `cron_set` removed any crontab line *containing* a helper's path, so an
  operator line that merely named a helper (`0 4 * * *
  /usr/bin/9router-go-backup --verify`, a pipe to `logger`) was deleted with our
  entry. Package-owned entries now carry a `# 9router-go:<owner>` tag and
  removal matches the tag (plus a byte-equal legacy line, so upgrades retire
  the untagged entries already installed).
