### fix(backup): take the backup lock in do_restore

`copy_state` took the `mkdir` lock because two interleaved writers on the live
database drop committed transactions; `do_restore` is a fourth writer of the
same file — it stops the service, deletes `$db-wal` and moves a different
database over it — and took none. A restore that interleaved with a LuCI
**Backup now** or a cron save deleted the `-wal` of a copy in flight, dropping
the committed transactions that backup had reported saving. The lock block is
extracted into `take_lock()` and `do_restore` calls it before anything is staged
or deleted, so a held lock leaves the live database byte-identical. The docs now
record that restore obeys the same lock, and a shell-harness case pins it.