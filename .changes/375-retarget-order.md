### The backup helper's rewrites land on the paths the harness retargeted

`retarget_helper` applied its specific rewrites after `retarget()`, which had
already rewritten `/var/run` and `/etc/init.d/9router-go` — so the absolute
replacement matched the tail of the rewritten string and produced a doubled
`PIDFILE=<tmp>/<tmp>/run/pid`, a path that never exists. `service_running` then
answered 1 forever, `was_running` was always 0, and the restart-after-copy line
never ran in any case. The specific rewrites now go first, the stop/start verbs
are recorded instead of discarded, and a live pid in the retargeted PIDFILE
proves the path is the one the script reads.
