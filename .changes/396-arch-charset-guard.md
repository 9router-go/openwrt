### The feed refuses an architecture outside the arch charset

The base URL was scheme- and field-checked before it was written, but the
architecture `detect_arch` returns was interpolated into the
`src/gz name url` line with no charset test. `DISTRIB_ARCH='mvebu extra'`
wrote a URL plus a stray field that opkg reads as a truncated path, and a
newline-carrying arch injected a second stanza the next `opkg update`
fetches.

`do_add` now refuses any arch outside `[0-9A-Za-z._-]`, naming it, before
anything is written. A shell-harness case drives the temp openwrt_release
with `DISTRIB_ARCH='mvebu extra'` and asserts the add refuses, names the
arch and writes nothing.