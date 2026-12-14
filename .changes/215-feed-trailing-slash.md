# fix(feed): strip trailing slashes before the scheme case

The arch is appended to the base with one slash, so a base carrying a
trailing slash registered `http://host//x86_64`. Trailing slashes are now
stripped before the scheme case is matched.
