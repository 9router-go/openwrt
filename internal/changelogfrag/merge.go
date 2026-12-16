package changelogfrag

import (
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"strings"
	"time"
)

// Merge returns CHANGELOG.md with every pending fragment filed under a new
// `## [<tag>] - <date>` heading, placed above the current topmost release and
// below the file title.
//
// It does not touch the filesystem. The `[Unreleased]` section is renamed
// rather than duplicated: after a merge the pending entries *are* the release,
// and leaving an empty `[Unreleased]` above it would be a section that always
// exists and never contains anything.
func Merge(root, tag string, now time.Time) (string, error) {
	if strings.TrimSpace(tag) == "" {
		return "", errors.New("changelogfrag: tag is required")
	}
	// The check runs on the tag as given, not on a trimmed copy: a byte
	// outside this set builds a heading the release page
	// can never match — the notes are extracted with `awk "/## \[$TAG\]/"`,
	// and a space or newline in the tag makes the file's `## [tag ] - date`
	// line differ from the tag the workflow searches for, so the page
	// silently falls back to the commit log. The bracket guard above catches
	// one shape of that; this is the rest of the set, mirroring the
	// Makefile's VERSION case.
	if !isTagBytes(tag) {
		return "", fmt.Errorf("changelogfrag: tag %q is not a usable heading: use only 0-9 A-Z a-z . _ + -", tag)
	}

	frags := readFragments(root)
	if len(frags) == 0 {
		if !hasFragmentFiles(root) {
			return "", errors.New("changelogfrag: no fragments to merge")
		}
	}

	current, readErr := os.ReadFile(filepath.Join(root, MainFile))

	// "Already inlined" is decided against the section this merge folds
	// into, and against nothing else: the `[Unreleased]` body, plus the
	// released section for this tag when the tag has already been folded
	// once. A whole-file search mistakes a body quoted under an older
	// release for the fragment's own entry and skips it — the entry then
	// never reaches the new section, and when every fragment is quoted
	// that way the release heading is stamped with nothing under it.
	foldTarget := ""
	unreleased, hasUnreleased := "", false
	foldAt := -1
	if readErr == nil {
		foldAt = releasedHeadingIndex(string(current), tag)
		if unreleased, hasUnreleased = unreleasedBody(string(current)); hasUnreleased {
			foldTarget = unreleased
		}
		if foldAt >= 0 {
			if foldTarget != "" {
				foldTarget += "\n"
			}
			foldTarget += sectionBody(string(current), foldAt)
		}
	}

	bodies := make([]string, 0, len(frags)+1)
	// Fragments first: they are the newer work, and this section has always been
	// read newest-first. The pre-split `[Unreleased]` body is older, so it lands
	// underneath — which is also where it appeared before the split.
	for _, f := range frags {
		// ApplyMerge writes the changelog first and removes the fragments
		// after, by design: a crash between the two leaves an entry already
		// inlined, and folding it again renders it twice under the release.
		// The duplicate is reported rather than dropped silently, because a
		// fragment that vanished without a trace reads as work that was
		// never shipped.
		if strings.Contains(foldTarget, f.body) {
			fmt.Fprintf(os.Stderr, "changelogfrag: skipping %s: its entry is already in %s\n", f.name, MainFile)
			continue
		}
		bodies = append(bodies, f.body)
	}
	if hasUnreleased {
		// Anything already sitting under `[Unreleased]` ships with this release.
		// Dropping it would silently delete every entry written before the
		// fragment split.
		bodies = append(bodies, unreleased)
	}
	if len(bodies) == 0 && len(frags) == 0 {
		// Nothing to fold: a folder of blank fragments leaves the changelog
		// exactly as it is. Stamping a heading with nothing under it would
		// advertise a release that carries no entries.
		if readErr != nil {
			return "", errors.New("changelogfrag: no fragments to merge")
		}
		return string(current), nil
	}
	// A second fold of the same tag — the documented path when a missed
	// fragment turns up after a release — appends to the section that tag
	// already has instead of opening a new one. A second `## [tag]` heading
	// hides the first from the awk extractor, and the extractor stops at the
	// second match, so the first section's entries vanish from the release
	// page without a trace.
	if foldAt >= 0 {
		if len(bodies) == 0 {
			// Every pending fragment is already inlined under a released
			// heading. Folding the same tag again would stamp its heading
			// with nothing under it, so the changelog stands as it is and
			// ApplyMerge clears the fragments.
			return string(current), nil
		}
		return foldIntoSection(string(current), foldAt, bodies), nil
	}
	release := fmt.Sprintf("## [%s] - %s\n\n%s", tag, now.Format("2006-01-02"), strings.Join(bodies, "\n\n"))

	// A blank file is absent, not present: os.ReadFile answers a 0-byte or
	// whitespace-only file with no error, so deciding on readErr alone ran
	// insertRelease on blank content and wrote `## [tag] - date` with no
	// `# Changelog` heading, while Assemble called the same bytes absent and
	// the two entry points disagreed about what was there.
	if readErr != nil || strings.TrimSpace(string(current)) == "" {
		// A first release has no CHANGELOG.md yet; the fragments become it.
		return "# Changelog\n\n" + release + "\n", nil
	}

	return insertRelease(string(current), release), nil
}

// ApplyMerge writes the merged changelog and removes the fragments it consumed.
//
// The removal is deliberately not atomic with the write: a crash between the two
// leaves fragments already inlined, which the next merge would duplicate, while
// deleting first would lose the entries outright. Duplicated entries are
// recoverable; vanished release notes are not.
func ApplyMerge(root, tag string, now time.Time) error {
	merged, err := Merge(root, tag, now)
	if err != nil {
		return fmt.Errorf("changelogfrag.ApplyMerge: %w", err)
	}

	main := filepath.Join(root, MainFile)
	if err := os.WriteFile(main, []byte(merged), 0o644); err != nil {
		return fmt.Errorf("changelogfrag.ApplyMerge: write %s: %w", main, err)
	}

	// Every fragment file is removed, blank ones included. readFragments
	// skips an empty body, so iterating it left a blank fragment behind
	// forever — and release.sh decides by `*.md` presence, so that one file
	// kept the release folding into a folder that never emptied.
	entries, err := os.ReadDir(filepath.Join(root, Dir))
	if err != nil {
		// Nothing to remove when the directory is gone.
		return nil
	}
	for _, e := range entries {
		if !isFragment(e) {
			continue
		}
		path := filepath.Join(root, Dir, e.Name())
		if err := os.Remove(path); err != nil {
			return fmt.Errorf("changelogfrag.ApplyMerge: remove %s: %w", path, err)
		}
	}
	return nil
}

// insertRelease places a version section above the topmost existing one, so
// versions stay in descending order down the file. The `[Unreleased]` section it
// replaces is dropped: its content is now under the tag.
//
// After the first merge there is no `[Unreleased]` heading left, so every later
// merge lands in the no-heading branch — which is exactly why that branch has
// to preserve the `# Changelog` title. Prepending the release above it instead
// would leave the file starting with `## [v1.9.11]` and permanently drop the
// title the reader sees above everything else.
func insertRelease(changelog, release string) string {
	at := unreleasedHeadingIndex(changelog)
	if at < 0 {
		if end, ok := titleEnd(changelog); ok {
			return strings.TrimRight(changelog[:end], "\n") + "\n\n" + release + "\n\n" + strings.TrimLeft(changelog[end:], "\n")
		}
		return release + "\n\n" + strings.TrimLeft(changelog, "\n")
	}

	rest := changelog[at:]
	next := strings.Index(rest[len(unreleasedHeading):], "\n## ")
	if next < 0 {
		// Only `[Unreleased]` was present: the whole remainder is that section.
		return strings.TrimRight(changelog[:at], "\n") + "\n\n" + release + "\n"
	}
	boundary := at + len(unreleasedHeading) + next + 1
	return changelog[:at] + release + "\n\n" + changelog[boundary:]
}

// releasedHeadingIndex returns the offset of the `## [<tag>] - <date>` line, or
// -1. The match is line-anchored and tag-anchored for the same reason
// unreleasedHeadingIndex's is: an entry body that quotes a heading of another
// release is prose, not the section, and the `]` boundary keeps `v1.9.1` from
// matching `## [v1.9.10]`.
func releasedHeadingIndex(changelog, tag string) int {
	prefix := "## [" + tag + "]"
	offset := 0
	for _, line := range strings.SplitAfter(changelog, "\n") {
		trimmed := strings.TrimRight(line, "\r\n \t")
		if strings.HasPrefix(trimmed, prefix) &&
			(len(trimmed) == len(prefix) || trimmed[len(prefix)] == ' ' || trimmed[len(prefix)] == '\t') {
			return offset
		}
		offset += len(line)
	}
	return -1
}

// sectionBody returns the text under the heading at offset at, up to the next
// `## ` heading — the body of that one section and nothing else. It is what
// "already inlined" is matched against, so the match can never reach into
// another release's entries, and a heading with no newline after it owns no
// body at all.
func sectionBody(changelog string, at int) string {
	rest := changelog[at:]
	if nl := strings.IndexByte(rest, '\n'); nl >= 0 {
		rest = rest[nl+1:]
	} else {
		return ""
	}
	if next := strings.Index(rest, "\n## "); next >= 0 {
		return rest[:next]
	}
	return rest
}

// foldIntoSection appends bodies to the end of the section starting at the
// heading offset at, leaving the heading itself — and every other release's
// entries — exactly as they are.
func foldIntoSection(changelog string, at int, bodies []string) string {
	rest := changelog[at:]
	head := rest
	after := ""
	if nl := strings.IndexByte(rest, '\n'); nl >= 0 {
		head, after = rest[:nl+1], rest[nl+1:]
	} else {
		head = rest + "\n"
	}

	section := after
	if next := strings.Index(after, "\n## "); next >= 0 {
		section, after = after[:next], after[next:]
	} else {
		after = ""
	}

	merged := strings.TrimRight(section, "\n")
	if merged != "" {
		merged += "\n\n"
	}
	merged += strings.Join(bodies, "\n\n") + "\n"
	return strings.TrimRight(changelog[:at]+head+merged+after, "\n") + "\n"
}

// unreleasedBody returns the text currently under `[Unreleased]`, up to the
// next `## ` heading. It reports false when there is no such section or when it
// is empty, and either way the merge proceeds with just the fragments.
func unreleasedBody(changelog string) (string, bool) {
	at := unreleasedHeadingIndex(changelog)
	if at < 0 {
		return "", false
	}

	rest := changelog[at+len(unreleasedHeading):]
	if next := strings.Index(rest, "\n## "); next >= 0 {
		rest = rest[:next]
	}
	body := strings.TrimSpace(rest)
	return body, body != ""
}

// unreleasedHeadingIndex returns the offset of the `## [Unreleased]` heading
// line, or -1. The match is line-anchored on purpose: entry bodies quote the
// marker when they describe the old shared-section workflow, and a substring
// search mistakes such a mention for the section itself — which once replaced
// the quoted text with a whole release mid-paragraph and left no version
// heading.
func unreleasedHeadingIndex(changelog string) int {
	offset := 0
	for _, line := range strings.SplitAfter(changelog, "\n") {
		if strings.TrimRight(line, "\r\n \t") == unreleasedHeading {
			return offset
		}
		offset += len(line)
	}
	return -1
}

// isTagBytes reports whether tag holds only bytes that may appear in a release
// tag. It mirrors the Makefile's VERSION case, which is the definition every
// other tag-shaped check in this repository uses: a tag the Makefile rejects
// would build a heading the release workflow cannot match.
func isTagBytes(tag string) bool {
	for i := 0; i < len(tag); i++ {
		c := tag[i]
		switch {
		case c >= '0' && c <= '9', c >= 'A' && c <= 'Z', c >= 'a' && c <= 'z':
		case c == '.', c == '_', c == '+', c == '-':
		default:
			return false
		}
	}
	return true
}

// titleEnd reports the offset just past the changelog's H1 title. A changelog
// that opens without one is malformed but still servable, so the caller falls
// back to prepending rather than failing the release over a cosmetic defect.
func titleEnd(changelog string) (int, bool) {
	rest := strings.TrimLeft(changelog, "\n")
	line, offset := rest, len(changelog)
	if at := strings.Index(rest, "\n"); at >= 0 {
		line, offset = rest[:at], len(changelog)-len(rest)+at+1
	}
	if !strings.HasPrefix(line, "# ") {
		return 0, false
	}
	return offset, true
}
