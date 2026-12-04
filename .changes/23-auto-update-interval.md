### `AUTO_UPDATE_INTERVAL_HOURS` reaches the gateway

The gateway reads `AUTO_UPDATE_INTERVAL_HOURS` to set how often its
background GitHub check runs, and falls back to its own interval when the
value is absent, zero or not a whole number. The package exported
`AUTO_UPDATE` but never the interval, so the check cadence was not
operator-controllable at all.

`auto_update_interval_hours` (numeric, default `0`) now ships in
`9router-go.config` and the init script's reads, and is documented in
`docs/OPENWRT.md`. It is exported only when it is a positive number: `0`
leaves the gateway's own interval in place, and a value that is not a whole
number — `daily`, `1.5`, an empty option — is ignored the same way, so an
operator typo never reaches the runtime.