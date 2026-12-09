### Fixed

- The `host` guard in `9router-go.init` and `9router-go-healthcheck` read "a
  colon may only appear among hex digits", which told an IPv6 literal from a
  host:port pair but let a pair whose host part is all hex digits through:
  `abcd:20130` was exported as `env HOST` (the gateway cannot bind it, exits
  on start, and procd restarts it every 5 seconds for an hour with nothing in
  the log) and probed as `http://[abcd:20130]:20130/health`, an address busybox
  wget cannot parse — every probe failed and the watchdog restarted a healthy
  gateway every `healthcheck_threshold` minutes forever. The health check also
  transcribed the rule more weakly than the init script implements it, so an
  IPv6 zone id (`fe80::1%eth0`) and an IPv4-mapped IPv6 (`::ffff:10.0.0.1`)
  passed the probe guard while the init refused them. One rule shape now runs
  in both scripts: a value with a colon is a bind address only when every
  character is a hex digit or a colon and it carries two colons or more.
  `docs/OPENWRT.md` already promised this behaviour for host:port pairs.