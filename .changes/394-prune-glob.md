### The backup rotation prunes only the stamp `do_scheduled` writes

`do_prune` globbed `$BACKUP_DIR/data-*.sqlite`, so any operator save named
inside the backup dir - `data-1999-annual.sqlite`, `data-keep-forever.sqlite`
- matched the glob, took one of the `backup_keep` slots and was deleted by
the rotation. The documented "never pruned" promise only ever covered the
default manual target (`data.sqlite`, which lives outside `$BACKUP_DIR`);
a save placed beside the scheduled copies is the same promise.

Both globs now name the fixed-width stamp `do_scheduled` writes
(`data-[0-9]{8}-[0-9]{4}.sqlite`), so the rotation only counts and deletes
scheduled copies. A shell-harness case places an annual file and a
keep-forever file beside 8 scheduled copies and asserts both survive with
the scheduled count at 7.