### fix(postinst): terminate the last line before appending to sysupgrade.conf

The keep-set append assumed `/etc/sysupgrade.conf` ends with a newline. An
operator-edited file that does not left the last line and the first appended path
concatenated (`/mnt/db-no-newline` + `/mnt/data/db`), so sysupgrade never
recognized the db entry and the database was discarded by the next "keep
settings" flash — and no later install repaired it, because the db line was
present. postinst now adds the terminator first when the file is non-empty and
its last byte is not a newline, using `tail -c 1` (busybox, present on 18.06).
A shell-harness case pins the no-final-newline shape.