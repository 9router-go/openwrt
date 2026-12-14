### The gateway's Cloudflare trust switch is now an option

The gateway reads three trust switches — `TRUSTED_PROXIES`, `TRUST_PROXY` and
`TRUST_CLOUDFLARE` — but the package surfaced only the first two and exported
only `TRUST_PROXY=true`, so an operator terminating the dashboard at
Cloudflare had no supported way to enable trust the gateway already knows how
to apply.

`trust_cloudflare` is an option in the config with the same boolean guard
`trust_proxy` carries, is exported as `TRUST_CLOUDFLARE=true` only when set,
and is documented and fielded on the LuCI page beside `trust_proxy`.
