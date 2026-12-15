### The `Packages` pair is replaced atomically

`Packages` and `Packages.gz` were written one after the other in place, so a failure on the second left the previous `.gz` beside the new plain index: opkg reads the `.gz`, sees no update, and a feed that has one appears to have none. Both files are now staged as `.tmp` and renamed only after both writes succeed.