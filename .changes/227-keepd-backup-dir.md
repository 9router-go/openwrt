# fix(keep.d): keep the two small files, not all of /etc/9router-go

The keep list carried the whole directory, scheduled database backups
included, into sysupgrade's RAM-staged tarball. Only runtime-version and
sysupgrade-data-dir are named now.
