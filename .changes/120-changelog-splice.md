### fix(changelog): the assembled changelog splices into a quoted mention and buries its title

`internal/changelogfrag.Assemble` renders `CHANGELOG.md` plus the pending
fragments, and its `splice` was the one path that never got the two guards the
release path carries. The `## [Unreleased]` heading was searched as a
substring, so a released entry quoting the marker mid-sentence was treated as
the section itself: the newest fragment landed inside that quote and split the
entry's sentence in half, below a released section. And with every entry already
folded into a release there was no heading to splice into, so the block was
prepended above the `# Changelog` title and the title sat in the middle of the
document. `merge.go` already fixed both — `unreleasedHeadingIndex` is
line-anchored and `insertRelease` keeps the title through `titleEnd` — so
`splice` now uses the same two helpers and both renderers agree. Two
`TestAssemble` cases pin the spellings and failed against the old code.