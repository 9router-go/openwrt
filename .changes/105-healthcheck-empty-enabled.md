### fix(healthcheck): an empty `enabled` option no longer stops the watchdog

- `9router-go-healthcheck` compared `enabled` and `healthcheck` as exact
  strings, so a present-but-empty option took the wrong branch: an empty
  `enabled` made the probe exit 0 while the init script — which maps anything
  that is not `0` or `1` to the option's default and starts the service — came
  up normally. The wedged-listener case that needs the probe was left
  uncovered, with no log line to show it.
- Both reads are now guarded the way `9router-go.init` guards the same two
  options: anything that is not `0` or `1` is the option's default, so an
  absent option and a set-but-empty one answer identically in both scripts.
- Two shell-harness cases run the shipped probe text against a UCI stub
  carrying `main.enabled=` and assert it still fires and counts the failure.