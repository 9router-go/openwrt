### The health check stops restarting a gateway that is still coming up

A gateway that needs minutes to answer `/health` after a restart — a large
database replay, a provider that stalls during start — was restarted every
`healthcheck_threshold` minutes forever: each restart cleared the failure
counter, the next run of probes failed again, and the watchdog never gave the
process the time it asked for.

- New UCI option `healthcheck_backoff` (minutes, `0` = off, the default). The
  restart that reaches `healthcheck_threshold` writes the expiry epoch into
  `/var/run/9router-go-healthcheck.backoff`, beside the failure counter, and
  every run before it exits `0` quietly without probing.
- A probe that succeeds clears the marker, so a gateway that came up early is
  monitored again from the next minute.
- A non-numeric value is ignored, exactly as `healthcheck_threshold` and
  `healthcheck_timeout` already are.
- `9router-go.config` carries the commented default, the LuCI page has the
  field beside the other two health-check options, and `docs/OPENWRT.md`
  documents the behaviour.
- Five shell-harness cases drive the real script: the window suppresses the
  probe, the probe resumes once it passes, a successful probe clears the
  marker, a malformed value is ignored, and a watchdog restart arms the
  window. Four of the five fail on the pre-change script.