## Fixed

- `9router-go-backup` read `data_dir` under `set -e` with the default on the
  *next* line, so a failing `uci -q get` aborted at the assignment and `save`,
  `scheduled`, `restore` and `list` all exited 1 with no output and wrote
  nothing. The default is now on the read itself, the same shape the healthcheck
  already uses.
