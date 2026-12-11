### fix(host): refuse a bind address that is not a canonical dotted quad

`option host` reached the runtime behind a character-set test alone for any
colon-free value, while Go's netip accepts an IPv4 address only as a
canonical dotted quad — four fields, each 0-255 with no leading zero.
`192.168.001.1`, `192.168.1.999`, `1.2.3.4.5` and `192.168.1.` were
therefore exported as HOST, the gateway's lookup failed on start and procd
respawned it every 5 seconds for an hour; the health check probed the same
unbindable URL every minute and the watchdog restarted it every
`healthcheck_threshold` minutes on top of that. The LuCI field stored the
same spellings with no error, so the page showed a Listen address the bind
never used. `v4_quad_ok` now guards the option in the init script, the
health check and the LuCI host field, falling back to all interfaces (and
probing loopback) with the logd line naming the change; a value whose bytes
are not all digits and dots stays a hostname the runtime resolves. The
shell harness carries the RED/GREEN pair (21 cases) and the LuCI
host-field pin grew the guard's shape.