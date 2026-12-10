### fix(init): refuse a colon-spelled host that is not an address

The `host` guard in the init script and the health check read a value
carrying two colons or more as an IPv6 literal, which is the shape of one
but not proof of one: a MAC's spelling (`aa:bb:cc:dd:ee:ff`) and a
truncated address (`fe80:12:34`) were exported as `HOST`, the gateway
cannot bind either (it exits on start and procd respawns it every 5
seconds for an hour), and the health check probed
`http://[fe80:12:34]:20130/health` forever, restarting the already
respawning gateway every `healthcheck_threshold` minutes. Both scripts now
accept a colon-spelled value only when it is an address — eight groups of
one to four hex digits, or fewer with exactly one `::` — and fall back to
the packaged default (`''` in the service, `127.0.0.1` in the probe) with a
logd line naming the value. The rule stays identical in the two scripts so
the service and the probe can never disagree about one config value, and
`docs/OPENWRT.md` now names the refused spellings beside the ones it
already listed.