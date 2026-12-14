### A stopped gateway no longer reads as running

The LuCI page and the backup helper answer `kill -0` on
`/var/run/9router-go.pid`, and the launcher writes it on every start — but
nothing removed it on exit, so a stale or reused pid reported a dead gateway as
running. `stop_service` now removes the file, `prerm` removes it too, and
`start_service` truncates it before the instance is spawned. Three harness
cases pin the behaviour, including the "stop the service, then the pidfile path
must not report running" gate.