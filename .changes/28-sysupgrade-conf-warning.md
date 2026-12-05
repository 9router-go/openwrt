## fix(postinst): warn when no sysupgrade.conf can record a custom data_dir

A custom `data_dir` is named to sysupgrade through `/etc/sysupgrade.conf`
(the keep.d drop-in is static). Install was silent when that file was
absent, so a minimal image looked fine and the next "keep settings" flash
discarded the database. postinst now warns — logger line plus an echo with
the two lines to add — and logs the already-recorded case. Harness: 115/115
with a RED-proven case for the no-file branch.