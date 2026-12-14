### A repeated fold lands inside the section it already has

`Merge()` never looked at whether `## [<tag>]` was already in CHANGELOG.md.
The documented manual path — fold, find a missed fragment, fold the same tag
again — then wrote a second, identically titled section, and `release.yml`'s
awk extractor stops at the second heading, so the first section's entries
silently vanished from the release page.

The merge now finds a line-anchored, tag-anchored `## [<tag>] - <date>` line
and folds into that section: the heading and its existing entries stay
exactly as they are and the new entries are appended at the end of that
section. A quoted heading in prose is still not a section, and a one-character
shorter tag still cannot match a longer one.