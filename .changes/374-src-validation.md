### A wrong `--src` names what is missing instead of a traceback

The harness validated `--src` as a directory, so the LuCI app directory,
`scripts/` and an empty directory all passed and the first `open()` died with a
raw `FileNotFoundError`: no case ran and nothing said why. The harness now
requires the scripts it drives — the six packaged helpers plus the LuCI tree's
two — and exits with one line naming what is missing, the way a bad argument
does.
