### The runtime copy is replaced on any recorded difference

`docs/OPENWRT.md` and `AGENTS.md` said the package binary is copied over the
runtime copy "when the package is newer". The shipped gate in `openwrt/postinst`
compares inequality (`[ "$recorded" != "$PKG_VERSION" ]`), so the recorded and
package versions differing in either direction re-copies — a downgrade
included, which the harness case `a differing recorded version replaces the
runtime copy` already pins.

The sentence now says "whenever the recorded version differs — a downgrade
included, because the comparison is an inequality and not a 'newer' test", and
keeps the "package always wins" rule beside it. Docs only, plus a ratchet test
that holds the two written claims to the shipped gate.