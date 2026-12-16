// Package changelogfrag assembles the changelog from a released CHANGELOG.md
// plus the per-PR fragments in .changes/.
//
// Every pull request used to prepend its entry at the top of `## [Unreleased]`.
// That made those few lines the hottest hunk in the repository, so any two PRs
// landing in the same window collided — and GitHub's web merge button ignores
// .gitattributes merge drivers entirely, so there was no setting that could have
// merged them automatically. A fragment per PR is a new unique file, so two
// concurrent PRs never share a line and cannot conflict.
package changelogfrag

import (
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"sort"
	"strings"
)

const (
	// Dir is the fragment directory, relative to the repository root.
	Dir = ".changes"

	// MainFile is the released changelog, relative to the repository root.
	MainFile = "CHANGELOG.md"

	unreleasedHeading = "## [Unreleased]"

	// FileSuffix is what a fragment's name must end in to be rendered.
	FileSuffix = ".md"
)

// Result is the assembled changelog plus the fragments that went into it.
type Result struct {
	// Markdown is CHANGELOG.md with the fragments spliced into the
	// `[Unreleased]` section.
	Markdown string
	// Fragments lists the fragment file names, in the order they were spliced.
	Fragments []string
	// Err is set only when nothing could be read at all, so a caller can fall
	// back to another source. A partial read is not an error: a changelog
	// missing one pending entry still beats failing the whole read.
	Err error
}

type fragment struct {
	name string
	body string
}

// Assemble reads the released changelog and the pending fragments under root,
// and returns whatever it could read. A missing CHANGELOG.md with fragments
// present is a valid state, and so is a changelog with no fragments at all.
func Assemble(root string) Result {
	frags := readFragments(root)
	names := make([]string, len(frags))
	bodies := make([]string, len(frags))
	for i, f := range frags {
		names[i] = f.name
		bodies[i] = f.body
	}

	main, _ := os.ReadFile(filepath.Join(root, MainFile))
	switch {
	case len(strings.TrimSpace(string(main))) > 0:
		return Result{
			Markdown:  splice(string(main), bodies),
			Fragments: names,
		}
	case len(bodies) > 0:
		// The same bytes Merge reads as "no changelog yet" - a missing, 0-byte
		// or whitespace-only file. The title is written here too, so a render
		// of the pending state and the release that folds it never disagree
		// about what those bytes meant.
		return Result{
			Markdown:  "# Changelog\n\n" + splice("", bodies),
			Fragments: names,
		}
	default:
		return Result{Err: errors.New("changelogfrag: no changelog or fragments found")}
	}
}

// readFragments loads every fragment, newest first.
//
// "Newest first" matches how CHANGELOG.md has always been read, and it is why
// the sort is on names and not on timestamps: fragments are named
// `<pr-number>-<slug>.md`, and a PR number orders them exactly the way they
// were merged. mtimes would reorder the whole list on any fresh clone or
// rebase, which would rewrite released history.
//
// A fragment that cannot be read, or that is empty, is skipped rather than
// fatal. One bad file must not take the changelog down for everyone else.
func readFragments(root string) []fragment {
	entries, err := os.ReadDir(filepath.Join(root, Dir))
	if err != nil {
		return nil
	}

	collected := make([]fragment, 0, len(entries))
	for _, e := range entries {
		if !isFragment(e) {
			continue
		}
		data, err := os.ReadFile(filepath.Join(root, Dir, e.Name()))
		if err != nil {
			continue
		}
		body := strings.TrimSpace(string(data))
		if body == "" {
			continue
		}
		collected = append(collected, fragment{name: e.Name(), body: body})
	}

	// Descending, because a higher PR number was written later and the
	// changelog has always been read newest-first: 219 goes above 217.
	sort.SliceStable(collected, func(i, j int) bool {
		return naturalLess(collected[j].name, collected[i].name)
	})
	return collected
}

// isFragment reports whether a directory entry is a changelog entry rather than
// documentation about the entries. `.changes/README.md` lives in the same
// directory and explains the workflow; rendering it would put contributor
// instructions above the release notes.
func isFragment(e os.DirEntry) bool {
	if e.IsDir() || !strings.HasSuffix(e.Name(), FileSuffix) {
		return false
	}
	return !strings.EqualFold(strings.TrimSuffix(e.Name(), FileSuffix), "README")
}

// fragmentNumber returns the PR number a fragment is attributed to: the digits
// before the first '-' in its name. `<pr-number>-<slug>.md` is the naming rule,
// so two fragments carrying the same number claim one PR however different
// their bodies are.
func fragmentNumber(name string) string {
	stem := strings.TrimSuffix(name, FileSuffix)
	if before, _, ok := strings.Cut(stem, "-"); ok {
		return before
	}
	return stem
}

// duplicateFragmentErrors reports the fragments under root that collide: two
// entries with the same body, or two entries claiming the same PR number.
// Comparing bodies alone accepted two fragments for one number, and the
// rendered changelog then showed two unrelated entries attributed to a single
// PR. A collision names the files involved, because the fix is a rename or a
// delete and the reader has to know which two.
func duplicateFragmentErrors(root string) []error {
	entries, err := os.ReadDir(filepath.Join(root, Dir))
	if err != nil {
		return []error{fmt.Errorf("read %s: %w", Dir, err)}
	}

	bodies := make(map[string]string)
	numbers := make(map[string][]string)
	var errs []error
	for _, e := range entries {
		if !isFragment(e) {
			continue
		}
		data, err := os.ReadFile(filepath.Join(root, Dir, e.Name()))
		if err != nil {
			return []error{fmt.Errorf("read %s: %w", e.Name(), err)}
		}
		body := strings.TrimSpace(string(data))
		if body == "" {
			continue
		}
		if first, ok := bodies[body]; ok {
			// Collect the collision and keep scanning rather than returning:
			// a tree can collide on both kinds at once, and an operator who
			// fixes only the one that was reported meets the second at the
			// tag step, after the version was already bumped.
			errs = append(errs, fmt.Errorf(
				"duplicate changelog fragment: %s and %s carry the same entry.\n"+
					"Keep the one named after its own PR number and delete the other.",
				first, e.Name()))
		} else {
			bodies[body] = e.Name()
		}
		numbers[fragmentNumber(e.Name())] = append(numbers[fragmentNumber(e.Name())], e.Name())
	}

	// ReadDir order is filename order, so the map iteration is the only
	// nondeterminism left: sort the numbers so the same tree always reports
	// the same collision first.
	ordered := make([]string, 0, len(numbers))
	for n := range numbers {
		ordered = append(ordered, n)
	}
	sort.Strings(ordered)
	for _, n := range ordered {
		if len(numbers[n]) > 1 {
			errs = append(errs, fmt.Errorf(
				"duplicate changelog fragment number %s: %s all claim it.\n"+
					"Keep the one named after its own PR number and rename or delete the other.",
				n, strings.Join(numbers[n], " and ")))
		}
	}
	return errs
}

// hasFragmentFiles reports whether .changes holds any fragment file at all,
// blank ones included. A folder of nothing but blank files is not an error
// state: release.sh already decided by presence that this is a fold, and
// erroring out there aborts the release after the version was bumped.
func hasFragmentFiles(root string) bool {
	entries, err := os.ReadDir(filepath.Join(root, Dir))
	if err != nil {
		return false
	}
	for _, e := range entries {
		if isFragment(e) {
			return true
		}
	}
	return false
}

// naturalLess compares two fragment names by digit runs as numbers, so
// `219-a.md` sorts after `88-b.md` the way it reads. A lexicographic sort puts
// `1000-` before `88-` because '1' < '8', and once PR numbers outgrow three
// digits that interleaves unrelated releases — the kind of quiet wrongness
// that makes a changelog untrustworthy.
func naturalLess(a, b string) bool {
	ai, bi := 0, 0
	for ai < len(a) && bi < len(b) {
		aDigit, bDigit := isDigit(a[ai]), isDigit(b[bi])
		if aDigit && bDigit {
			aStart, bStart := ai, bi
			for ai < len(a) && isDigit(a[ai]) {
				ai++
			}
			for bi < len(b) && isDigit(b[bi]) {
				bi++
			}
			aNum := strings.TrimLeft(a[aStart:ai], "0")
			bNum := strings.TrimLeft(b[bStart:bi], "0")
			if len(aNum) != len(bNum) {
				return len(aNum) < len(bNum)
			}
			if aNum != bNum {
				return aNum < bNum
			}
			continue
		}
		if a[ai] != b[bi] {
			return a[ai] < b[bi]
		}
		ai++
		bi++
	}
	return len(a)-ai < len(b)-bi
}

func isDigit(c byte) bool { return c >= '0' && c <= '9' }

// splice inserts the fragments directly beneath the `[Unreleased]` heading so
// they read as the newest work, leaving every released section untouched.
//
// A changelog with no `[Unreleased]` section — everything already folded into a
// release — gets the fragments spliced under the file's title instead, the way
// merge.go's insertRelease puts a release heading there. Dropping them would
// silently hide shipped work, which is the one failure mode this split was
// meant to avoid, and prepending them above the title would leave `# Changelog`
// heading nothing.
func splice(changelog string, frags []string) string {
	if len(frags) == 0 {
		return changelog
	}

	// Blank-line separated, not newline separated. A fragment usually ends on
	// a list item and the next one opens with `###`; without the blank line, a
	// markdown renderer keeps that heading inside the list item, so the entry
	// renders as body text of the previous bullet instead of as its own heading.
	block := unreleasedHeading + "\n\n" + strings.Join(frags, "\n\n") + "\n"

	// The heading is matched as a whole line, never as a substring: a released
	// entry that quotes the marker mid-sentence ("the shared `## [Unreleased]`
	// section is gone") is prose about the old workflow, not the section, and
	// treating the quote as one splices the fragment into the middle of that
	// sentence. merge.go's unreleasedHeadingIndex is line-anchored for the same
	// reason, so both renderers agree on where the section is.
	at := unreleasedHeadingIndex(changelog)
	if at < 0 {
		if end, ok := titleEnd(changelog); ok {
			return strings.TrimRight(changelog[:end], "\n") + "\n\n" + block + "\n" +
				strings.TrimLeft(changelog[end:], "\n")
		}
		return block + "\n" + strings.TrimLeft(changelog, "\n")
	}

	insert := at + len(unreleasedHeading)
	rest := changelog[insert:]
	if !strings.HasPrefix(rest, "\n") {
		rest = "\n" + rest
	}
	return changelog[:insert] + "\n\n" + strings.Join(frags, "\n\n") + "\n" + rest
}
