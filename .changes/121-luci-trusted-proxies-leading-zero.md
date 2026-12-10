### LuCI: trusted_proxies refuses leading-zero octets and prefix lengths

The LuCI `trusted_proxies` field accepted IPv4 spellings Go's `netip` refuses — a
leading-zero octet (`192.168.001.1`) and a leading-zero CIDR bits field
(`192.168.1.0/024`, `fd00::/08`) — so the page stored and showed a list the
gateway never reads. The field now refuses those spellings beside its existing
`/33` and `/129` refusals; five new shell-harness cases pin the behaviour
through the stub-CBI round of the shipped `main.lua`.