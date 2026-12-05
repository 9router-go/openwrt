## Fixed

- `restore` wrote the rollback to the fixed name `<db>.before-restore`, so a
  second restore overwrote it with the second restore's previous state and the
  way back to the database the first restore had replaced was gone. The rollback
  now rotates: `.before-restore` holds the undo of the last restore,
  `.before-restore.1` the one before it, and older generations are dropped.
