### An unbindable port no longer respawn-loops the service

`start_service` passed `9router-go.main.port` to the gateway verbatim: a
non-numeric or out-of-range value became a procd respawn loop whose only
trace was a logd line nobody read, and the health check — which already
clamped its own copy of the option for the probe URL — probed a different
port than the service tried to bind. The port is now clamped to `20130`
with a logger line when it is not a number or falls outside `1-65535`,
the way `mem_limit` and `nofile_limit` already are, so the probe and the
service can never disagree. A valid port passes through untouched, the
ceiling included.