### The dead public feed is no longer advertised

The GitHub Pages feed this repo pointed operators at
(`luqman-v1.github.io/9router-go/openwrt`) answers 404 — no feed is
published — so a documented install ended at an `opkg update` fetch error
that named neither the dead URL nor the working path.

- `9router-go-feed add` now requires a URL (argument or `FEED_BASE`) and
  prints the release-page path when none is given, instead of registering
  a feed that fails the next `opkg update`. The explicit-URL form the VM
  suite uses is unchanged.
- `postinst` prints the release-page update path instead of
  `Feed : 9router-go-feed add (enables "opkg upgrade")`.
- The Makefile's `IPK_BASE_URL` default is empty (relative `Filename`
  entries, what a local `make ipk` serves) instead of the dead URL; the
  release workflow already passes the release download URL.
- `docs/OPENWRT.md` install and update sections lead with the release
  page and describe `9router-go-feed` as the self-served-feed path.
