## Fixed

- Postinst appended a custom `data_dir` to `/etc/sysupgrade.conf` but never
  reconciled it. Moving `data_dir` — to another mount, or back to the default —
  left the old pair in the file forever: the live pair was either never
  appended or sat beside a path that holds nothing, and the keep list stopped
  describing the box. The pair this package added is now recorded in
  `/etc/9router-go/sysupgrade-data-dir` and reconciled on every install;
  hand-written lines are never touched, and a default `data_dir` removes both
  the pair and the record.
