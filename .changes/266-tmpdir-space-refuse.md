### A harness that cannot run says so, instead of dying mid-suite

Every path the suite splices into generated shell text is built from the temp
directory or from `--src`, and two of those splices are not quoted: a space
word-splits inside the prelude's `eval` or a redirection, and the run dies
mid-file with no summary. This repository supports Windows developers on
purpose, where spaced profiles are the norm.

The harness now refuses before any case runs — if `TMPDIR`'s directory or
`--src` holds a byte outside `A-Za-z0-9._/-`, it prints which one and what to
change and exits 2 — and the `CFG_data_dir` splice goes through `shquote()`,
which is what every other CFG value already did.