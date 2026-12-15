### A failed watchdog restart is logged, and no quiet window is armed for it

The watchdog's restart was `... >/dev/null 2>&1 || true`, and the init's
`start_service` answers 1 when it cannot even mkdir the data dir. With
`healthcheck_backoff > 0` the quiet window was then written regardless, so
a failed restart left the gateway wedged AND suppressed the probe that would
have retried for backoff minutes, with no log line - and backoff > 0 is
exactly what an operator sets because the gateway needs time to come up.

The status is now captured, a failed restart is logged, and both windows -
the throttle marker and the backoff expiry - are armed only on success, so
the next failing probe run retries the restart. A shell-harness case runs
the watchdog with UCI_BACKOFF=10 against an init.d stub whose restart exits
1 and asserts the backoff marker is not written, the throttle marker stays
unset, and the failure is logged.