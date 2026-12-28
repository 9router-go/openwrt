### fix(backup): refuse a manual save into the rotation under a stamp-shaped name (#711)

- `9router-go-backup save` now refuses a target matching `$BACKUP_DIR/$SCHEDULED_STAMP` with a message naming the collision, so an operator's manual copy under a `data-<YYYYMMDD-HHMM>.sqlite` name is no longer written into the rotation's own glob and deleted by the next scheduled prune.
- New harness case 8m asserts the refusal and that the default manual save still works; docs/OPENWRT.md's "never pruned" sentence names the refusal.