## fix(backup): a re-save leaves the previous media archive beside the new database (Closes #32)

`restore` extracts `<in>.uploads.tar` beside whatever database it just wrote,
so an archive left by an earlier save restores media the operator has since
deleted. A save whose uploads directory is empty (or whose `tar` is missing)
now removes the previous archive — the same rule the `-wal` sibling already
followed. Harness case beside it; RED on the unpatched script.