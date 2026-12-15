### The backup copy waits for the stopped gateway to exit, and confirms the restart

`stop_service` asks procd for a SIGTERM and returns immediately, and the
gateway's handler drains: it can still have SQLite open for writes when the
`cp` runs, the exact half-written page the script's header says the stop
exists to prevent. Symmetrically, the restart after the copy was
`... || true`, so a backup that took the gateway down could leave it down
while printing `saved ... to ...`, and the healthcheck's stop-gate then read
'not running' forever so nothing probed or restarted it.

The copy now records the pid before the stop and waits, bounded, for the
exit - a gateway wedged in shutdown warns instead of holding the backup
hostage - and `start_service` checks the init's status and confirms the
pidfile names a live process again, exiting loud when it did not. A
shell-harness case drives an init stub whose stop leaves a live pid for 3s
and asserts the copy is delayed until that pid is gone; a second case
asserts a gateway that did not come back up is a loud failure, not silence.