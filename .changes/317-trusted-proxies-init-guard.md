### `trusted_proxies` is checked entry by entry before the service exports it

`start_service` exported the UCI list verbatim, and the gateway's
`ParseCIDRList` skips an entry it cannot parse instead of failing: a
hand-edited `option trusted_proxies '192.168.1.0/33'` was exported and the
gateway trusted only the parseable entries, so with `trust_proxy` on, a range
with a bad mask was silently untrusted while nothing anywhere said so. Every
other export in the init script is guarded; this one now is too. A busybox
per-entry test (a canonical dotted quad or an IPv6 literal with RFC 4291's
trailing dotted quad expanded, plus an optional `/bits` with no leading zero)
runs before the export, one bad entry refuses the whole list rather than the
good half being exported, and the refusal names the entry in the log.