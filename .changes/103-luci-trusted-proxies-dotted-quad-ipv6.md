## Fixed

- The LuCI `trusted_proxies` guard judged an IPv6 entry against a
  hex-and-colon charset, so RFC 4291's alternative form — the low 32 bits
  written as a dotted quad (`2001:db8::192.168.1.1/64`,
  `2001:db8:1:2:3:4:192.168.1.1`, `::ffff:10.0.0.1/128`) — was refused next to
  the field while the gateway's `ParseCIDRList` parses it with `netip` and
  accepts it. The dotted quad is expanded to the two 16-bit groups it stands
  for before the group/colon rules run, so one set of rules judges both
  spellings; the forms `netip` refuses are still refused, including a quad that
  is not the address's final two groups and an octet outside 0-255.
  `docs/OPENWRT.md` and `openwrt/9router-go.config` name the accepted spelling.