## Fixed

- `start_service` read `data_dir` and used it as a path with no guard, so an
  empty option — a LuCI form that never wrote the field, a hand-edited
  `option data_dir ''` — sent the empty value to `mkdir -p "/db"` at the
  filesystem root: created on a writable overlay, refused on a read-only
  image (where the service then refused to start at all), and in both cases
  an empty `DATA_DIR` was exported while the keep list archives
  `/opt/9router/db`. `postinst`, `prerm`, the backup helper and the launcher
  all map an empty or absent value to `/opt/9router`; the service is now the
  one reader that did not, and the guard is the same `case` shape the five
  booleans already carry.