### A tag that cannot build a matchable heading is refused

`Merge()` rejected only brackets in the release tag and then used the tag
verbatim in the `## [<tag>] - <date>` heading. The release page extracts those
notes with `awk "/## \[$TAG\]/"`, so a tag carrying a space produced a heading
the extractor can never match and the notes silently fell back to the commit
log; a newline inside the tag broke the section boundary itself.

The tag as given is now checked with `isTagBytes`, mirroring the Makefile's
`VERSION` case — the same definition the rest of the repository uses — and any
byte outside `0-9 A-Z a-z . _ + -` is an error naming the tag. The bracket
guard is subsumed by that set, and the tag is no longer trimmed into the
heading, so a trailing space fails loudly instead of quietly renaming the
release.