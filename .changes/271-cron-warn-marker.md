### Fixed

- `warn_cron_absent`'s comment claimed the marker lives in `/etc/9router-go`, "so a
  fixed box never warns again", while the code writes `/var/run` (tmpfs) and the
  warning repeats on every boot. The comment is the defect — a marker on flash
  would be a write every boot for a warning nobody needs repeated — and it now
  states the shipped once-per-boot contract. Covered by a new shell-harness case:
  RED against the comment's claim (a third boot still warned), GREEN against the
  shipped contract (429/429).
