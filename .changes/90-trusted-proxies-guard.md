### `trusted_proxies` accepts the IPv6 and bare forms the docs promise

The LuCI write guard matched only an IPv4 CIDR, so `fd00::/8`, `::1`,
`2001:db8::/32`, a bare address and a list with a space after the comma
were dropped with no write and no error, while the docs promise a bare
address is read as `/32` or `/128`. The page now accepts an IPv4 or IPv6
CIDR and a bare address, normalises the list, and refuses anything else
with an error beside the field instead of a silent empty save.

The packaged CBI tree also failed to parse — `main.lua:212` closed
`translate()` with an unbalanced paren, so the whole page 500d on every
open. Fixed in the same change; the shell harness loads the shipped
`main.lua` against a stub CBI environment, so the spellings the docs
promise are asserted against what the form actually stores.
