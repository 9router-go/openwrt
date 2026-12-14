### A missing file is a FAIL, not a traceback

Cases read files the shipped script may not have written — the crontab table on
an image with no cron package — and `open(...).read()` on a missing path ended
the whole run in a traceback before the summary printed. `text_of()` already
returned `None` for a missing path but was defined 1,700 lines below the cases
that needed it, so nobody could call it.

It now sits next to `run()` at module scope, and the four sites that read a
possibly-missing file use it with `or ""`, so a missing file is an ordinary
named FAIL with the full summary after it.