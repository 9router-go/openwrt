### A disabled watchdog forks nothing but the switch read

Cron ran the watchdog every minute whatever the config said, and the
script read healthcheck_threshold, healthcheck_timeout and
healthcheck_backoff (three uci forks), evaluated the backoff file and forked
the init.d status call before the healthcheck and enabled switches told it
there was nothing to do. On a box with `option healthcheck 0` or
`enabled 0` - the documented way to turn the watchdog off - every one of
those forks still ran each minute.

The two switch reads now sit immediately after the file paths and before
every option read, so a disabled watchdog forks nothing but the switch read
that proves it. A shell-harness case runs the watchdog with
healthcheck=0 and asserts the init.d stub is never called, no probe runs,
and the only uci reads left are the switch itself.