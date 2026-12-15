### A fragment whose entry is already inlined folds only once

`ApplyMerge` writes the changelog before it removes the fragments, by
design, so a crash between the two leaves an entry inlined while the
fragment file survives. The next fold rendered it again, and the release
notes printed the same line back to back.

A fragment whose body is already in `CHANGELOG.md` is now skipped and
named on stderr, so the duplicate is reported rather than dropped
silently. A second fold of the same tag with nothing new to add leaves
the changelog exactly as it is instead of stamping a heading with
nothing under it.