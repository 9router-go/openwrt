### A zero health check timeout is no deadline at all

`healthcheck_timeout` was bounded from above only, so `0` passed the numeric
guard and both length tests and the probe ran as `wget -q -T 0`. busybox wget
reads a zero deadline as no deadline — the read alarm behind `-T` is cancelled
— so a listener that accepts the connection and never answers hangs the probe
for as long as the kernel holds the socket open. A gateway with a wedged
listener is exactly the case the watchdog exists to catch, and it never fires;
and because cron runs its jobs one at a time, the scheduled backup entry behind
the probe never runs either.

The timeout now carries a floor beside its ceiling, the same shape the init
script applies to `port`, `mem_limit` and `nofile_limit`, so a value that
cannot mean "seconds per probe" is the shipped default. `healthcheck_threshold`
and `healthcheck_backoff` keep their existing bounds: 0 is meaningful for both
(restart on the first failure, and off).

The shell harness grew two cases (248 total) that drive the shipped script
against a zero timeout and assert the probe carries the shipped deadline; on
the unpatched script the probe ran with `-T 0`.