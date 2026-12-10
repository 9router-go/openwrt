### LuCI: the Listen address field now refuses what the service refuses

The LuCI `host` field validated with the platform's generic `host` datatype and
carried no guard, while `9router-go.init` exports `HOST` only for a spelling it
can bind — an IPv4 address, a hostname, or an IPv6 literal, RFC 4291's
dotted-quad spelling of an address's low 32 bits included — and falls back to
every interface for any other; the health check reads the same option with the
same rule. The page stored the spellings the service refuses (a host:port
pair, a MAC's six hex groups, a truncated address, `:::`) and kept showing one
while the bind silently fell back to every interface, and the dotted-quad IPv6
spellings the runtime binds were left to the platform's parser.

The field now carries the runtime's rule the way `trusted_proxies` and
`backup_time` do: `v6_group_count` and `is_ipv6_literal` settle whether a
colon-spelled value is an address at all, `v6_expand_quad` rewrites a trailing
dotted quad to the two hex groups it stands for, an empty submission deletes
the option (the service's own default), and a refused submission leaves the
stored address standing. What the page accepts is what the service exports.