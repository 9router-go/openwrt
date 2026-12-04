### `TRUST_PROXY` and `TRUSTED_PROXIES` reach the gateway

The gateway resolves the client IP from `X-Forwarded-For` / `X-Real-IP`
only when one of the two is in its environment, and the package exported
neither — an operator putting the dashboard behind a LAN reverse proxy
had no way to make the gateway see the real client IP. Two options now
ship in `9router-go.config` and the init script's reads, documented in
`docs/OPENWRT.md`.

`trust_proxy` (bool, default 0) exports `TRUST_PROXY=true` and trusts the
proxy ranges the gateway knows. `trusted_proxies` (string, default empty)
exports a comma-separated CIDR list for a proxy outside those ranges, and
wins when both are set. Each is exported only when set, so an empty
option leaves the gateway's own default in place.

Trusted proxy headers let a caller claim any client IP — that is how the
login-attempt bucket and the client-IP log get spoofed — so the default
is off and enabling it stays an operator decision, as the config comment
and the docs both state.