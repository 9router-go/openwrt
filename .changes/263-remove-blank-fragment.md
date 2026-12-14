### A blank fragment no longer survives the fold

`ApplyMerge` removed the fragments `readFragments()` returned, and
`readFragments` skips an empty body, so a blank fragment was left behind by
every fold. One surviving blank file was also enough to fail the release:
`release.sh` decides by `*.md` presence, so a blank-only folder ran the merge —
which answered "no fragments to merge" and aborted the release after the
version was bumped.

The removal now walks the directory and deletes every entry `isFragment()`
accepts, blank ones included, and a folder of nothing but blank files is a
no-op fold rather than an error: the changelog keeps exactly what it had and
the blank file is cleared.