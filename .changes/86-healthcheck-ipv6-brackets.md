### Fixed

- fix(healthcheck): bracket an IPv6 literal in the probe URL. An IPv6 bind
  (`host='::1'`, `host='2001:db8::1'`) survived the host guard and then built
  `http://$host:$port/health`, which busybox `wget` parses as one bad address
  (`wget: bad address '2001:db8::1:20130'`) — so every probe failed and the
  watchdog restarted a healthy gateway every `healthcheck_threshold` minutes
  forever. The literal is now bracketed (`http://[$host]:$port/health`), the
  form busybox parses; the shell harness asserts the bracketed URL reaches
  `wget` for `::1` and `2001:db8::1`.