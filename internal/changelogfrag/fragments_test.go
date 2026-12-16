package changelogfrag

import (
	"os"
	"path/filepath"
	"strings"
	"testing"
)

// newRepo writes a temporary repository root holding the given files. Keys are
// slash-separated paths relative to the root, so a case can create both
// CHANGELOG.md and .changes/*.md without a fixture tree per case.
func newRepo(t *testing.T, files map[string]string) string {
	t.Helper()
	root := t.TempDir()
	for path, body := range files {
		full := filepath.Join(root, filepath.FromSlash(path))
		if err := os.MkdirAll(filepath.Dir(full), 0o755); err != nil {
			t.Fatalf("mkdir %s: %v", full, err)
		}
		if err := os.WriteFile(full, []byte(body), 0o644); err != nil {
			t.Fatalf("write %s: %v", full, err)
		}
	}
	return root
}

const released = "# Changelog\n\n## [Unreleased]\n\n## [v1.9.9] - 2026-10-01\n\n- initial\n"

// The split exists because every PR used to edit the same lines at the top of
// `[Unreleased]`, which is why two PRs landing together collided. These cases
// pin the property that actually replaced it: distinct fragments both survive.
func TestAssemble(t *testing.T) {
	tests := []struct {
		name      string
		files     map[string]string
		wantParts []string
		absent    []string
		wantErr   bool
	}{
		{
			name: "fragments appear newest-first inside [Unreleased]",
			files: map[string]string{
				"CHANGELOG.md":           released,
				".changes/217-policy.md": "### policy fix",
				".changes/219-chat.md":   "### chat fix",
			},
			wantParts: []string{"### chat fix", "### policy fix", "## [v1.9.9] - 2026-10-01", "- initial"},
		},
		{
			// A lexicographic sort puts "1000-" before "88-" because '1' < '8',
			// which would silently reorder shipped work.
			name: "PR numbers order numerically, not lexicographically",
			files: map[string]string{
				"CHANGELOG.md":         released,
				".changes/88-small.md": "### entry 88",
				".changes/1000-big.md": "### entry 1000",
				".changes/219-mid.md":  "### entry 219",
			},
			wantParts: []string{"### entry 1000", "### entry 219", "### entry 88"},
		},
		{
			name: "a changelog with no fragments is served unchanged",
			files: map[string]string{
				"CHANGELOG.md": released,
			},
			wantParts: []string{"## [Unreleased]", "## [v1.9.9] - 2026-10-01", "- initial"},
		},
		{
			// Everything already folded into a release: there is no heading to
			// splice into, and dropping the fragments would hide shipped work.
			name: "a changelog with no [Unreleased] section still shows fragments",
			files: map[string]string{
				"CHANGELOG.md":         "# Changelog\n\n## [v1.9.9] - 2026-10-01\n\n- initial\n",
				".changes/219-chat.md": "### chat fix",
			},
			wantParts: []string{"## [Unreleased]", "### chat fix", "## [v1.9.9] - 2026-10-01"},
		},
		{
			// The pending section belongs under the file's title, the way
			// merge.go's insertRelease puts a release heading there. Prepending
			// the block instead leaves `# Changelog` sitting in the middle of
			// the document, below an entry it is supposed to head.
			name: "a folded changelog keeps its title above the pending section",
			files: map[string]string{
				"CHANGELOG.md":         "# Changelog\n\n## [v1.9.9] - 2026-10-01\n\n- initial\n",
				".changes/219-chat.md": "### chat fix",
			},
			wantParts: []string{"# Changelog", "## [Unreleased]", "### chat fix", "## [v1.9.9] - 2026-10-01"},
		},
		{
			// A released entry that quotes the marker mid-sentence is not the
			// section: merge.go's unreleasedHeadingIndex is line-anchored for
			// exactly this reason, and splice() searched for the same string as
			// a substring. The fragment then landed inside the quoted text and
			// split the entry's own sentence in half.
			name: "a quoted [Unreleased] mention is not a section",
			files: map[string]string{
				"CHANGELOG.md": "# Changelog\n\n## [v1.9.9] - 2026-10-01\n\n" +
					"- the shared `## [Unreleased]` section is gone\n",
				".changes/219-chat.md": "### chat fix",
			},
			wantParts: []string{"# Changelog", "## [Unreleased]", "### chat fix",
				"## [v1.9.9] - 2026-10-01", "- the shared `## [Unreleased]` section is gone"},
		},
		{
			// Before the first release CHANGELOG.md may not exist yet.
			name: "fragments alone are enough",
			files: map[string]string{
				".changes/219-chat.md": "### chat fix",
			},
			wantParts: []string{"## [Unreleased]", "### chat fix"},
		},
		{
			name: "non-markdown files and empty fragments are ignored",
			files: map[string]string{
				"CHANGELOG.md":            released,
				".changes/219-chat.md":    "### chat fix",
				".changes/NOTES.txt":      "scratch note, not a changelog entry",
				".changes/220-blank.md":   "\n\n   \n",
				".changes/archive/old.md": "### archived draft",
			},
			wantParts: []string{"### chat fix"},
		},
		{
			// `.changes/README.md` explains the workflow to contributors. It is a
			// sibling of the entries, not one, and rendering it would put
			// contributor instructions at the top of the changelog.
			name: "the directory README is not rendered as an entry",
			files: map[string]string{
				"CHANGELOG.md":         released,
				".changes/README.md":   "# Changelog fragments\n\nHow to write one.",
				".changes/219-chat.md": "### chat fix",
			},
			wantParts: []string{"### chat fix"},
			absent:    []string{"How to write one."},
		},
		{
			name:    "nothing at all reports an error",
			files:   map[string]string{},
			wantErr: true,
		},
		{
			// One unreadable file must not cost the reader the whole changelog.
			name: "a missing changelog with an empty fragment directory still errors",
			files: map[string]string{
				".changes/": "",
			},
			wantErr: true,
		},
	}

	for _, tt := range tests {
		t.Run(tt.name, func(t *testing.T) {
			got := Assemble(newRepo(t, tt.files))

			if (got.Err != nil) != tt.wantErr {
				t.Fatalf("Err = %v, wantErr %v", got.Err, tt.wantErr)
			}
			if tt.wantErr {
				return
			}

			// Order is the contract, so assert on position, not on presence.
			at := -1
			for _, part := range tt.wantParts {
				next := strings.Index(got.Markdown[max(at+1, 0):], part)
				if next < 0 {
					t.Fatalf("missing %q after offset %d in:\n%s", part, at, got.Markdown)
				}
				at += next + 1
			}
			for _, unwanted := range append(tt.absent, "scratch note") {
				if strings.Contains(got.Markdown, unwanted) {
					t.Errorf("%q was rendered into the changelog", unwanted)
				}
			}
		})
	}
}

// A fragment that was added must be visible — a silently dropped fragment reads
// as work that never existed.
func TestAssembleReportsFragmentNames(t *testing.T) {
	root := newRepo(t, map[string]string{
		"CHANGELOG.md":           released,
		".changes/217-policy.md": "### policy fix",
		".changes/219-chat.md":   "### chat fix",
	})

	got := Assemble(root)

	want := []string{"219-chat.md", "217-policy.md"}
	if len(got.Fragments) != len(want) {
		t.Fatalf("Fragments = %v, want %v", got.Fragments, want)
	}
	for i := range want {
		if got.Fragments[i] != want[i] {
			t.Errorf("Fragments[%d] = %q, want %q", i, got.Fragments[i], want[i])
		}
	}
}

// A released heading must survive verbatim: the release page's notes are
// extracted by awk-matching `## [<tag>]`, and the splice adds text right above
// that boundary.
func TestAssembleKeepsReleasedSectionHeadingIntact(t *testing.T) {
	root := newRepo(t, map[string]string{
		"CHANGELOG.md":         released,
		".changes/219-chat.md": "### chat fix",
	})

	got := Assemble(root)

	if strings.Count(got.Markdown, "## [v1.9.9] - 2026-10-01") != 1 {
		t.Errorf("released heading is not intact once, got:\n%s", got.Markdown)
	}
	if strings.Index(got.Markdown, "### chat fix") > strings.Index(got.Markdown, "## [v1.9.9]") {
		t.Errorf("fragment was placed after the released section, got:\n%s", got.Markdown)
	}
}

// Markdown parses a heading that directly follows another fragment's list item
// as a lazy continuation line — the entry vanishes into the previous bullet.
// The blank line between fragments is the whole fix, so pin its absence.
func TestAssembleSeparatesFragmentsWithBlankLine(t *testing.T) {
	root := newRepo(t, map[string]string{
		"CHANGELOG.md":         released,
		".changes/219-chat.md": "### chat fix\n\n- detail\n",
		".changes/217-x.md":    "### policy fix\n\n- detail\n",
	})

	got := Assemble(root)

	if strings.Contains(got.Markdown, "- detail\n### ") {
		t.Errorf("fragments are not blank-line separated, a heading would be parsed as list continuation:\n%s", got.Markdown)
	}
	for _, body := range []string{"### chat fix", "### policy fix"} {
		at := strings.Index(got.Markdown, body)
		if at < 0 {
			t.Fatalf("missing %q in:\n%s", body, got.Markdown)
		}
		if got.Markdown[at-1] != '\n' || (at > 1 && got.Markdown[at-2] != '\n') {
			t.Errorf("%q is not preceded by a blank line:\n%s", body, got.Markdown)
		}
	}
}

// Two fragments carrying the same body are one entry rendered twice. The
// duplicate that is not numbered sorts first, so the copy the reader sees at the
// top of the changelog is the one that should not be there at all. Two fragments
// claiming one PR number are the same defect with different bodies: both are
// reported, and both name the files so the fix (a rename or a delete) is
// obvious.
//
// This guard reads the repository's own `.changes/` directory, so it fails on the
// tree that carries the duplicate rather than on a fixture.
func TestRepoFragmentsAreNotDuplicated(t *testing.T) {
	for _, err := range duplicateFragmentErrors(filepath.Join("..", "..")) {
		t.Error(err)
	}
}

// A tree carrying both a duplicated body and a duplicated number used to
// report only the body collision: the loop returned on the first duplicate,
// so the operator renamed one file, re-ran the release and met the second
// collision at the tag step. One pass has to report both, each naming its
// files, so the whole fix is visible before anything is merged.
func TestABodyCollisionDoesNotHideTheNumberCollision(t *testing.T) {
	root := newRepo(t, map[string]string{
		".changes/100-a.md": "### entry a",
		".changes/100-b.md": "### entry b",
		".changes/200-a.md": "### entry a",
	})

	errs := duplicateFragmentErrors(root)

	if len(errs) != 2 {
		t.Fatalf("duplicateFragmentErrors = %v, want the body collision and the number collision", errs)
	}
	joined := errs[0].Error() + errs[1].Error()
	bodyOK := strings.Contains(joined, "carry the same entry") &&
		strings.Contains(joined, "100-a.md") && strings.Contains(joined, "200-a.md")
	numberOK := strings.Contains(joined, "number 100") &&
		strings.Contains(joined, "100-a.md") && strings.Contains(joined, "100-b.md")
	if !bodyOK || !numberOK {
		t.Errorf("collision report is incomplete: %v", errs)
	}
}

// The body-only check accepted two fragments for one PR number whenever their
// text differed, and the rendered changelog then showed two unrelated entries
// attributed to a single PR. A fixture pair with distinct bodies is the case
// that check could not see; a single fragment for the number must still pass.
func TestFragmentsClaimingOneNumberAreCaught(t *testing.T) {
	for _, tt := range []struct {
		name    string
		files   map[string]string
		wantErr bool
	}{
		{
			name: "two fragments claiming one PR number collide",
			files: map[string]string{
				".changes/31-a.md": "### entry a",
				".changes/31-b.md": "### entry b",
			},
			wantErr: true,
		},
		{
			name: "one fragment for a number passes",
			files: map[string]string{
				".changes/31-a.md": "### entry a",
			},
		},
	} {
		t.Run(tt.name, func(t *testing.T) {
			errs := duplicateFragmentErrors(newRepo(t, tt.files))
			if (len(errs) > 0) != tt.wantErr {
				t.Fatalf("duplicateFragmentErrors = %v, wantErr %v", errs, tt.wantErr)
			}
			if !tt.wantErr {
				return
			}
			// The message has to name both files: the fix is to rename or
			// delete one of them, and a reader cannot act on "a number
			// collides".
			joined := ""
			for _, err := range errs {
				joined += err.Error()
			}
			for _, want := range []string{"31-a.md", "31-b.md"} {
				if !strings.Contains(joined, want) {
					t.Errorf("collision does not name %s: %v", want, errs)
				}
			}
		})
	}
}
