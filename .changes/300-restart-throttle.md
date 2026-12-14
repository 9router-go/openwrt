### Fixed

- A gateway that cannot start was restarted every `healthcheck_threshold` minutes
  forever: the restart armed no window and carried no throttle, and with the shipped
  `healthcheck_backoff=0` nothing limited it, so an unstartable binary was restarted
  from cron on every run of failures with no procd part in the decision. The restart
  now records its epoch in `/var/run/9router-go-healthcheck.restarted` and is refused
  inside `max(healthcheck_backoff, healthcheck_threshold)` minutes; the probe keeps
  running, and a healthy probe clears the marker. Covered by a new shell-harness
  case (RED before: two restarts from six failing probes; GREEN after: one restart,
  one throttled line, 430/430).
