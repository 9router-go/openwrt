### init

- `log_level` now exports only debug/info/warn/error, the levels the LuCI page offers; any other hand-edited value exports nothing and logs `log_level '<value>' is not a level the gateway has, exporting nothing` instead of reaching the gateway verbatim.
