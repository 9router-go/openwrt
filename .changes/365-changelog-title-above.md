### The release never lands above the `# Changelog` title

Two placements were wrong on the same code path. A title-only `CHANGELOG.md` —
`# Changelog` with no trailing newline — left `titleEnd` with no newline to
find, so it answered offset 0 with ok=true and both callers wrote the new
section above the title. And a 0-byte or whitespace-only file was read as
present by `Merge` (which then wrote an untitled release) and as absent by
`Assemble`, so the two entry points disagreed about what the same bytes meant.
`titleEnd` now reports the end of the last line when there is no newline, a
blank file is absent on both paths, and both write the `# Changelog` title.
