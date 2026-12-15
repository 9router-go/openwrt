### The dashboard link now points at the configured bind host

The LuCI status page built its "Open dashboard" link from `SERVER_NAME` /
`HTTP_HOST` — the address the operator reached LuCI on — and ignored
`option host` entirely. With `host='127.0.0.1'` (the documented LAN-off
setting) a LAN browser followed a link to a port bound to loopback, and an
IPv6 bind was emitted unbracketed (`http://2001:db8::1:20130/`), an address
no browser resolves.

The link is now built from the configured bind: an IPv6 literal is
bracketed, a loopback bind renders a note instead of a dead href, and an
empty or every-interface bind keeps the shape-gated `SERVER_NAME`, because
the gateway listens on that address too. The request-derived value is still
rendered through `pcdata()`, and the shell harness executes the shipped
template's own preamble to assert the link address for each spelling.