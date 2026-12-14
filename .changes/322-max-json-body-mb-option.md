### `MAX_JSON_BODY_SIZE_MB` is now a UCI option, exported with the gateway's own bound

The gateway reads `MAX_JSON_BODY_SIZE_MB` as a first-class key (default
10 MiB, bound 1..1024) and treats an out-of-range value as a boot failure,
which on OpenWrt is a procd respawn loop. No environment file or `.env`
exists on a router, so an operator whose largest request bodies exceed
10 MiB had no supported ceiling override and got a hard `413`. The new
`max_json_body_mb '0'` option is exported as `MAX_JSON_BODY_SIZE_MB` only
when it is a whole number 1..1024 — the gateway's own bound mirrored, with
the magnitude bounded before the range test — so a typo can never fail the
boot; anything else exports nothing and is logged naming the value, and `0`
(the default) means "the gateway's own ceiling" as silently as an absent
option. A LuCI field and a docs section ship with it.