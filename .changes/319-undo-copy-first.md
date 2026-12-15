### The undo rotation no longer destroys the undo generation before the copy

- `do_restore` rotated the rollback (`<db>.before-restore.1` deleted, `<db>.before-restore` renamed to `.1`) before copying the replaced database to `<db>.before-restore`; when that copy failed on a full disk the restore was not applied and both undo generations were gone. The copy now lands on a staged `.before-restore.new` first, the rotation runs only on success, and the move into place is last — the same staged-name pattern the restore's own database copy already uses.
- The harness adds `a failed undo copy keeps both undo generations` and `a good restore still rotates after the failed undo copy`, forcing only the undo copy to fail.
