- `do_prune` bounds `backup_keep`'s magnitude before its range test: an
  oversized numeric option made `[` fail to parse instead of answering, and
  busybox arithmetic wrapped `total - keep` to a positive number, so the
  rotation's early return never fired and every scheduled backup was deleted.