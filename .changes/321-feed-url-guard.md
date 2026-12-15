### `9router-go-feed add` refuses a base opkg cannot parse

- Only the scheme was checked. A base with a newline wrote an injected second `src/gz` line opkg then fetched; a base with a space wrote a URL that ended at the space with the rest read as the line's comment, so the real feed 404s with nothing naming the cause. A base with whitespace, `#` or a backslash is now refused beside the scheme test, and `feed_line` writes the line with `printf '%s\n'` instead of busybox `echo`, which reads backslash escapes through.
- The harness adds four refusal cases (space, newline, hash, backslash), each asserting a non-zero exit and a byte-identical customfeeds.conf.
