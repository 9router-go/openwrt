## Fixed

- `do_restore` removed the live database's `-wal` before the copies that can fail,
  so a restore that ran out of disk space aborted under `set -e` with committed
  transactions already deleted, no failure message, and the service left down. The
  incoming file is staged to `.tmp` first and the `-wal`/`-shm` are removed only
  after it lands and the rollback is recorded. The rollback copy is guarded too,
  and now carries the WAL that sat beside it — undoing a restore used to hand back
  a database whose uncheckpointed writes were already lost.
