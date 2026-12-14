### `log_format` is not "ignored" — it is not exported at all

The docs said a `log_format` value other than `text`/`json` is ignored, so a
typo read like an absent option. The init script exports `LOG_FORMAT` only
inside its `text|json` case arm, so any other value exports nothing and the
gateway keeps its own built-in default. `docs/OPENWRT.md` now names that export
rule in the prose and in the inline `uci set` comment.