### `log_level` now reaches the gateway

`9router-go.init` exported `LOG_LEVEL="$log_level"` without ever reading the
option, so every start passed an empty value and the gateway kept its built-in
default: the setting documented in `9router-go.config`, `docs/OPENWRT.md` and
the LuCI page did nothing. The init script now reads
`9router-go.main.log_level` and guards the export on a non-empty value, matching
how `host` and `jwt_secret` are exported.

Two new shell-harness cases drive the real script text: a non-empty level
reaches procd as `env LOG_LEVEL=<level>`, and an empty option exports nothing
while the start still exits 0.