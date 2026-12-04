### A feed URL with no scheme is refused, not written into the conf

`9router-go-feed add` accepted any string as the feed base and wrote it into
`/etc/opkg/customfeeds.conf` verbatim. A base with no scheme
(`github.com/x/y`, `feed.example.com/9router`) produced a `src/gz` line opkg
cannot fetch, and the operator's next `opkg update` failed with a fetch error
that named neither the bad line nor the expected form. PR #7 removed the dead
default URL, so a hand-typed base is the only path into `add` and it was
never validated.

- `do_add` now accepts only `http://` and `https://` bases, matched
  case-insensitively (URLs are pasted out of browsers), and refuses anything
  else before the conf file is touched — with a message that names the
  expected form and shows a correct example. An empty argument is still
  rejected as before.
- The https TLS-provider preflight fires for an uppercase scheme too.
- The shell harness pins it: a scheme-less base exits non-zero and writes
  nothing, `HTTPS://feed.invalid` registers, and the no-URL case still names
  the release page.
- `docs/OPENWRT.md` documents the requirement where feed registration is
  described.