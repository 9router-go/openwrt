## fix(init): a host typo is the same respawn loop the port clamp fixed (Closes #31)

`host` was exported unchecked and the health check probed the same value, so a
URL, a path, whitespace or a host:port pair reached `HOST`: the gateway exits
on start, procd restarts every 5 seconds for an hour, and the watchdog
restarts the wedged process every threshold minutes forever. Both scripts now
refuse the same spellings with their own fallback — all interfaces for the
service, loopback for the probe — while IPv6 literals pass through. Harness
grew to 128 cases; RED on the unpatched scripts shows the defect verbatim.