### `LOG_FILE` and `LOG_FORMAT` reach the gateway

The gateway reads `LOG_FILE` (its own log file) and `LOG_FORMAT`
(`text` or `json`), but the package exported neither — the only log
destination was the process's stdout, which procd pipes into logd. Both
options now ship in `9router-go.config` and the init script's reads, and
are documented in `docs/OPENWRT.md`.

`LOG_FILE` is exported only when non-empty; `LOG_FORMAT` is passed
through only when it names a format the gateway has, so a typo reads
like an absent option. Both default to stdout, so an operator who never
asked for a file gets none — and the docs name `/tmp` first, because a
path on flash is a wear decision.