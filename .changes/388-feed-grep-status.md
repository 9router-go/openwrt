### `9router-go-feed` refuses a read error instead of blanking customfeeds.conf

- `do_add` and `do_remove` both piped `grep -v … || true` into a tmp file,
  which treated could-not-read the same as no-line-matched: grep exit 2 left
  tmp empty, the `mv` replaced customfeeds.conf with it, and every other
  registered feed was destroyed while the command answered 0 — the failure
  #310 fixed in postinst's `conf_write`, never carried to the second conf
  file this package owns. Both sites now capture the grep status, and on a
  status above 1 remove tmp, name the conf file and leave it unchanged.
- The harness drives both verbs against an unreadable conf and asserts a
  non-zero exit, the naming message, a byte-identical conf and no leftover
  tmp.