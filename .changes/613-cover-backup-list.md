### test(harness): cover `9router-go-backup list`, the one verb with no case

- The shell harness drove save, scheduled, prune and restore but never `list`, so a regression that broke the verb an operator reaches for first — a missing `BACKUP_DIR` guard, an `ls` failure under `set -e`, or the verb dropped from the dispatch — shipped with every case green.
- Two cases beside the backup block: `list` on a state with no backup directory prints its no-backups line, writes nothing to stderr and exits 0; `list` after a save names the file the copy wrote.