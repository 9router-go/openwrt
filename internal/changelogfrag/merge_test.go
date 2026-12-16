package changelogfrag

import (
	"io"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

var mergeTime = time.Date(2026, time.December, 2, 0, 0, 0, 0, time.UTC)

// The release page's notes are extracted with `awk "/## \[$TAG\]/"`, so a tag
// containing a bracket would miss that match and the page would silently fall
// back to raw commit subjects.
func TestMergeRejectsUnusableTag(t *testing.T) {
	tests := []struct {
		name    string
		tag     string
		wantErr bool
	}{
		{name: "empty tag", tag: "   ", wantErr: true},
		{name: "tag with an open bracket", tag: "v1.9.11[1]", wantErr: true},
		{name: "tag with a close bracket", tag: "v1.9.11]", wantErr: true},
		// A space inside the tag writes `## [v1.9.11 ] - date`, which the
		// release workflow's awk match never finds, so the notes fall back to
		// the commit log. A newline is worse: it ends the heading line.
		{name: "tag with a trailing space", tag: "v1.9.11 ", wantErr: true},
		{name: "tag with an embedded newline", tag: "v1.9.11\nx", wantErr: true},
		{name: "plain tag", tag: "v1.9.11", wantErr: false},
	}

	for _, tt := range tests {
		t.Run(tt.name, func(t *testing.T) {
			root := newRepo(t, map[string]string{
				"CHANGELOG.md":         released,
				".changes/219-chat.md": "### chat fix",
			})

			_, err := Merge(root, tt.tag, mergeTime)
			if tt.wantErr {
				if err == nil {
					t.Fatalf("Merge(%q) succeeded, want error", tt.tag)
				}
				return
			}
			if err != nil {
				t.Fatalf("Merge(%q): %v, want success", tt.tag, err)
			}
		})
	}
}

func TestMerge(t *testing.T) {
	frags := map[string]string{
		"CHANGELOG.md":         released,
		".changes/219-chat.md": "### chat fix",
		".changes/217-x.md":    "### policy fix",
	}

	t.Run("files the fragments under the tag, newest first", func(t *testing.T) {
		got, err := Merge(newRepo(t, frags), "v1.9.11", mergeTime)
		if err != nil {
			t.Fatalf("Merge: %v", err)
		}

		assertOrder(t, got, []string{
			"## [v1.9.11] - 2026-12-02",
			"### chat fix",
			"### policy fix",
			"## [v1.9.9] - 2026-10-01",
		})
	})

	t.Run("drops the emptied [Unreleased] section", func(t *testing.T) {
		// `[Unreleased]` that lingers above a release is a section that always
		// exists and never holds anything, which is worse than not having it.
		got, err := Merge(newRepo(t, frags), "v1.9.11", mergeTime)
		if err != nil {
			t.Fatalf("Merge: %v", err)
		}

		if strings.Contains(got, unreleasedHeading) {
			t.Errorf("[Unreleased] survived the merge, leaving a section that is always empty:\n%s", got)
		}
	})

	t.Run("creates the file when there is no changelog yet", func(t *testing.T) {
		root := newRepo(t, map[string]string{".changes/219-chat.md": "### chat fix"})

		got, err := Merge(root, "v1.9.11", mergeTime)
		if err != nil {
			t.Fatalf("Merge: %v", err)
		}

		if !strings.HasPrefix(got, "# Changelog\n") {
			t.Errorf("a first release must still produce a titled file, got:\n%s", got)
		}
		assertOrder(t, got, []string{"## [v1.9.11] - 2026-12-02", "### chat fix"})
	})

	t.Run("refuses to run with nothing pending", func(t *testing.T) {
		// Silently rewriting the file here would stamp a release heading with a
		// date covering work that was never described.
		if _, err := Merge(newRepo(t, map[string]string{"CHANGELOG.md": released}), "v1.9.11", mergeTime); err == nil {
			t.Fatal("Merge with no fragments succeeded, want error")
		}
	})

	// A merge removes the `[Unreleased]` heading, so the next release takes a
	// different branch. When that branch prepended above the file title instead
	// of below it, the second release silently destroyed the `# Changelog`
	// heading for every reader afterwards.
	t.Run("two releases in a row keep the title and stay in order", func(t *testing.T) {
		root := newRepo(t, frags)

		first, err := Merge(root, "v1.9.11", mergeTime)
		if err != nil {
			t.Fatalf("first Merge: %v", err)
		}
		if err := os.WriteFile(filepath.Join(root, MainFile), []byte(first), 0o644); err != nil {
			t.Fatalf("write changelog: %v", err)
		}
		if err := os.Remove(filepath.Join(root, Dir, "219-chat.md")); err != nil {
			t.Fatalf("remove fragment: %v", err)
		}

		second, err := Merge(root, "v1.9.12", mergeTime)
		if err != nil {
			t.Fatalf("second Merge: %v", err)
		}

		if !strings.HasPrefix(second, "# Changelog\n") {
			t.Errorf("the second release dropped the file title:\n%s", second)
		}
		assertOrder(t, second, []string{
			"# Changelog",
			"## [v1.9.12] - 2026-12-02",
			"## [v1.9.11] - 2026-12-02",
			"### policy fix",
			"## [v1.9.9] - 2026-10-01",
		})
	})

	// A changelog's own `[Unreleased]` section may hold entries written before
	// the split. A merge that replaced that section with the fragments alone
	// would delete all of it on the first release, and the unit tests above
	// would miss it because their fixture had an empty `[Unreleased]`.
	t.Run("entries already under [Unreleased] ship with the release", func(t *testing.T) {
		root := newRepo(t, map[string]string{
			"CHANGELOG.md":         "# Changelog\n\n## [Unreleased]\n\n### pre-split fix\n\n- detail\n\n## [v1.9.9] - 2026-10-01\n\n- initial\n",
			".changes/219-chat.md": "### chat fix",
		})

		got, err := Merge(root, "v1.9.11", mergeTime)
		if err != nil {
			t.Fatalf("Merge: %v", err)
		}

		assertOrder(t, got, []string{
			"## [v1.9.11] - 2026-12-02",
			"### chat fix",
			"### pre-split fix",
			"## [v1.9.9] - 2026-10-01",
		})
	})

	// Entry bodies quote the old marker when they describe the shared-section
	// workflow ("every PR wrote under `## [Unreleased]`"). A substring search
	// mistakes that mention for the section: the release landed mid-paragraph,
	// the quoted text was replaced, and no version heading was created.
	t.Run("a quoted [Unreleased] mention is not a section", func(t *testing.T) {
		root := newRepo(t, map[string]string{
			"CHANGELOG.md":         "# Changelog\n\n## [v1.9.9] - 2026-10-01\n\nEvery PR wrote under `## [Unreleased]` back then.\n",
			".changes/219-chat.md": "### chat fix",
		})

		got, err := Merge(root, "v1.9.11", mergeTime)
		if err != nil {
			t.Fatalf("Merge: %v", err)
		}

		assertOrder(t, got, []string{
			"# Changelog",
			"## [v1.9.11] - 2026-12-02",
			"### chat fix",
			"## [v1.9.9] - 2026-10-01",
			"Every PR wrote under `## [Unreleased]` back then.",
		})
	})
}

// ApplyMerge writes the changelog before it removes the fragments, by design,
// so a crash between the two leaves an entry inlined while the fragment
// survives. The next fold renders it twice, and the reader sees one release
// printing the same line back to back.
//
// The fold target is the section this merge writes into, so the crash case
// is a re-fold of the tag that was being released: the entry sits under
// `## [v1.9.10]` and the fold is v1.9.10's own. A body sitting only under
// an older tag is a different situation — see the test below.
func TestMergeSkipsAFragmentAlreadyInlined(t *testing.T) {
	root := newRepo(t, map[string]string{
		"CHANGELOG.md":           "# Changelog\n\n## [v1.9.10] - 2026-11-01\n\n### chat fix\n\n## [v1.9.9] - 2026-10-01\n\n- initial\n",
		".changes/220-chat.md":   "### chat fix",
		".changes/219-policy.md": "### policy fix",
	})

	stderr := captureStderr(t)
	got, err := Merge(root, "v1.9.10", mergeTime)
	if err != nil {
		t.Fatalf("Merge: %v", err)
	}
	said := stderr()

	if n := strings.Count(got, "### chat fix"); n != 1 {
		t.Fatalf("entry rendered %d times, want 1:\n%s", n, got)
	}
	if !strings.Contains(got, "### policy fix") {
		t.Errorf("the pending entry was dropped:\n%s", got)
	}
	if !strings.Contains(said, "220-chat.md") {
		t.Errorf("the skipped fragment was not reported, want it named:\n%s", said)
	}
}

// A fragment body that also sits under an OLDER release is work this
// release still needs: the whole-file "already inlined" search treated that
// copy as the fragment's own entry and skipped it, so the entry never
// reached the new section and the heading was stamped with nothing under
// it. The older release keeps its copy; the new section gets one too.
func TestMergeMatchesAnInlinedFragmentWithinItsSection(t *testing.T) {
	root := newRepo(t, map[string]string{
		"CHANGELOG.md":         "# Changelog\n\n## [v1.9.16] - 2026-11-20\n\n- bump the version\n\n## [v1.9.15] - 2026-11-10\n\n- initial\n",
		".changes/400-bump.md": "- bump the version",
	})

	stderr := captureStderr(t)
	got, err := Merge(root, "v1.9.17", mergeTime)
	if err != nil {
		t.Fatalf("Merge: %v", err)
	}
	said := stderr()

	if n := strings.Count(got, "- bump the version"); n != 2 {
		t.Fatalf("entry rendered %d times, want 2 (once under v1.9.16, once under the new heading):\n%s", n, got)
	}
	assertOrder(t, got, []string{
		"## [v1.9.17] - 2026-12-02",
		"- bump the version",
		"## [v1.9.16] - 2026-11-20",
	})
	if strings.Contains(said, "400-bump.md") {
		t.Errorf("the fragment was skipped as an already-inlined duplicate:\n%s", said)
	}
}

// The `[Unreleased]` body ships with this release, so it is part of the fold
// target too: a fragment whose entry already sits there would otherwise be
// rendered a second time under the new heading.
func TestMergeSkipsAFragmentAlreadyInUnreleased(t *testing.T) {
	root := newRepo(t, map[string]string{
		"CHANGELOG.md":         "# Changelog\n\n## [Unreleased]\n\n### chat fix\n\n## [v1.9.9] - 2026-10-01\n\n- initial\n",
		".changes/220-chat.md": "### chat fix",
	})

	stderr := captureStderr(t)
	got, err := Merge(root, "v1.9.11", mergeTime)
	if err != nil {
		t.Fatalf("Merge: %v", err)
	}
	said := stderr()

	if n := strings.Count(got, "### chat fix"); n != 1 {
		t.Fatalf("entry rendered %d times, want 1:\n%s", n, got)
	}
	if !strings.Contains(said, "220-chat.md") {
		t.Errorf("the skipped fragment was not reported, want it named:\n%s", said)
	}
}

// captureStderr swaps os.Stderr for a pipe and returns the captured text once
// the caller has read it. A fragment skipped for being a duplicate must be
// reported, and a report nobody can see is the same as silence.
func captureStderr(t *testing.T) func() string {
	t.Helper()
	r, w, err := os.Pipe()
	if err != nil {
		t.Fatalf("pipe: %v", err)
	}
	orig := os.Stderr
	os.Stderr = w
	t.Cleanup(func() { os.Stderr = orig })

	captured := make(chan string, 1)
	go func() {
		data, _ := io.ReadAll(r)
		captured <- string(data)
	}()

	return func() string {
		w.Close()
		out := <-captured
		os.Stderr = orig
		return out
	}
}

// A missed fragment after a release is the documented reason to fold the same
// tag a second time. A second `## [tag]` heading makes the release page's awk
// extractor stop at the second heading, so the first section's entries vanish
// from the notes without a trace.
func TestMergeFoldsIntoAnAlreadyReleasedTag(t *testing.T) {
	root := newRepo(t, map[string]string{
		"CHANGELOG.md":           "# Changelog\n\n## [v1.9.10] - 2026-11-01\n\n- first entry\n\n## [v1.9.9] - 2026-10-01\n\n- initial\n",
		".changes/220-missed.md": "### missed fragment",
	})

	got, err := Merge(root, "v1.9.10", mergeTime)
	if err != nil {
		t.Fatalf("Merge: %v", err)
	}

	if n := strings.Count(got, "## [v1.9.10]"); n != 1 {
		t.Fatalf("heading count = %d, want 1:\n%s", n, got)
	}
	assertOrder(t, got, []string{
		"## [v1.9.10] - 2026-11-01",
		"- first entry",
		"### missed fragment",
		"## [v1.9.9] - 2026-10-01",
		"- initial",
	})
}

// A changelog that is a bare `# Changelog` title with no trailing newline puts
// the H1 and nothing else on one line. titleEnd found no newline in the trimmed
// content and answered offset 0 with ok=true, so both callers sliced
// `changelog[:0]` + block + `changelog[0:]` and placed the release ABOVE the
// title. The comments on both callers name exactly that as the failure the
// branch exists to prevent; only the trailing-newline case was covered.
// A blank file is the same class from the other side: Merge decided "no
// changelog" on the read error alone, so a 0-byte or whitespace-only file ran
// insertRelease on blank content and ApplyMerge wrote an untitled file, while
// Assemble treated the same bytes as absent. The two entry points have to
// agree on what those bytes mean before either writes a release.
func TestMergeKeepsTheTitleAboveTheRelease(t *testing.T) {
	frag := map[string]string{".changes/219-chat.md": "### chat fix"}
	tests := []struct {
		name      string
		changelog string
	}{
		{name: "a title with no trailing newline", changelog: "# Changelog"},
		{name: "a title with a trailing newline", changelog: "# Changelog\n"},
		{name: "an empty file", changelog: ""},
		{name: "a whitespace-only file", changelog: "  \n\t\n"},
	}

	for _, tt := range tests {
		t.Run(tt.name, func(t *testing.T) {
			files := map[string]string{"CHANGELOG.md": tt.changelog}
			for k, v := range frag {
				files[k] = v
			}
			root := newRepo(t, files)

			got, err := Merge(root, "v1.9.11", mergeTime)
			if err != nil {
				t.Fatalf("Merge: %v", err)
			}
			if !strings.HasPrefix(got, "# Changelog\n") {
				t.Errorf("the release was written above the file title, or with no title at all:\n%s", got)
			}
			assertOrder(t, got, []string{"# Changelog", "## [v1.9.11] - 2026-12-02", "### chat fix"})
		})
	}
}

// The same three byte shapes through the other entry point. Assemble treats a
// blank or whitespace-only CHANGELOG.md as absent, so a release merged over one
// has to land somewhere the reader sees it: under the title when there is one,
// and a titled file when there is not.
func TestAssembleKeepsTheTitleAboveTheFragments(t *testing.T) {
	tests := []struct {
		name      string
		changelog string
		want      bool
	}{
		{name: "a title with no trailing newline", changelog: "# Changelog", want: true},
		{name: "a title with a trailing newline", changelog: "# Changelog\n", want: true},
		{name: "an empty file", changelog: "", want: false},
		{name: "a whitespace-only file", changelog: "  \n\t\n", want: false},
	}

	for _, tt := range tests {
		t.Run(tt.name, func(t *testing.T) {
			files := map[string]string{".changes/219-chat.md": "### chat fix"}
			if tt.changelog != "" {
				files["CHANGELOG.md"] = tt.changelog
			}
			got := Assemble(newRepo(t, files))

			if tt.want && !strings.HasPrefix(got.Markdown, "# Changelog\n") {
				t.Errorf("the fragments were written above the file title:\n%s", got.Markdown)
			}
			if !tt.want && strings.HasPrefix(got.Markdown, "## [Unreleased]") {
				t.Errorf("the fragments were written above the file title:\n%s", got.Markdown)
			}
			assertOrder(t, got.Markdown, []string{"## [Unreleased]", "### chat fix"})
		})
	}
}

func TestApplyMerge(t *testing.T) {
	t.Run("consumes the fragments it inlined", func(t *testing.T) {
		root := newRepo(t, map[string]string{
			"CHANGELOG.md":         released,
			".changes/219-chat.md": "### chat fix",
		})

		if err := ApplyMerge(root, "v1.9.11", mergeTime); err != nil {
			t.Fatalf("ApplyMerge: %v", err)
		}

		// A fragment left behind would be inlined again by the next merge.
		entries, err := os.ReadDir(filepath.Join(root, Dir))
		if err != nil {
			t.Fatalf("read .changes: %v", err)
		}
		for _, e := range entries {
			if !e.IsDir() && strings.HasSuffix(e.Name(), FileSuffix) {
				t.Errorf("fragment %s survived the merge", e.Name())
			}
		}

		onDisk, err := os.ReadFile(filepath.Join(root, MainFile))
		if err != nil {
			t.Fatalf("read changelog: %v", err)
		}
		if !strings.Contains(string(onDisk), "### chat fix") {
			t.Errorf("entry was not written to the changelog:\n%s", onDisk)
		}
	})

	// A blank fragment has an empty body, which readFragments skips, so the
	// old removal loop — that same function's output — left it behind on
	// every fold. One surviving blank file keeps release.sh folding into a
	// folder that never empties.
	t.Run("removes a blank fragment beside a real one", func(t *testing.T) {
		root := newRepo(t, map[string]string{
			"CHANGELOG.md":          released,
			".changes/219-chat.md":  "### chat fix",
			".changes/220-blank.md": "\n\n   \n",
		})

		if err := ApplyMerge(root, "v1.9.11", mergeTime); err != nil {
			t.Fatalf("ApplyMerge: %v", err)
		}

		entries, err := os.ReadDir(filepath.Join(root, Dir))
		if err != nil {
			t.Fatalf("read .changes: %v", err)
		}
		if len(entries) != 0 {
			t.Fatalf(".changes/ still holds %d entries, want none", len(entries))
		}
	})

	// A blank-only folder is a no-op fold, not a failure: release.sh already
	// decided by `*.md` presence that this release folds fragments, so an
	// error here aborts the release after the version was bumped. The
	// changelog keeps what it had — there is nothing to add.
	t.Run("a blank-only folder folds without an error", func(t *testing.T) {
		root := newRepo(t, map[string]string{
			"CHANGELOG.md":          released,
			".changes/220-blank.md": "\n\n   \n",
		})
		before, err := os.ReadFile(filepath.Join(root, MainFile))
		if err != nil {
			t.Fatalf("read changelog: %v", err)
		}

		if err := ApplyMerge(root, "v1.9.11", mergeTime); err != nil {
			t.Fatalf("ApplyMerge: %v, want nil", err)
		}

		entries, err := os.ReadDir(filepath.Join(root, Dir))
		if err != nil {
			t.Fatalf("read .changes: %v", err)
		}
		if len(entries) != 0 {
			t.Fatalf(".changes/ still holds %d entries, want none", len(entries))
		}
		after, err := os.ReadFile(filepath.Join(root, MainFile))
		if err != nil {
			t.Fatalf("read changelog: %v", err)
		}
		if string(after) != string(before) {
			t.Errorf("a fold with nothing to merge rewrote the changelog")
		}
	})

	t.Run("leaves the changelog untouched when there is nothing to merge", func(t *testing.T) {
		root := newRepo(t, map[string]string{"CHANGELOG.md": released})
		before, err := os.ReadFile(filepath.Join(root, MainFile))
		if err != nil {
			t.Fatalf("read changelog: %v", err)
		}

		if err := ApplyMerge(root, "v1.9.11", mergeTime); err == nil {
			t.Fatal("ApplyMerge with no fragments succeeded, want error")
		}

		after, err := os.ReadFile(filepath.Join(root, MainFile))
		if err != nil {
			t.Fatalf("read changelog: %v", err)
		}
		if string(after) != string(before) {
			t.Errorf("a failed merge rewrote the changelog:\nbefore:\n%s\nafter:\n%s", before, after)
		}
	})
}

// assertOrder walks want in sequence and fails on the first part that is missing
// or out of order. Position is the contract here: the file is read top to bottom
// and every failure above was a reordering, not a disappearance.
func assertOrder(t *testing.T, got string, want []string) {
	t.Helper()
	at := -1
	for _, part := range want {
		next := strings.Index(got[at+1:], part)
		if next < 0 {
			t.Fatalf("missing %q after offset %d in:\n%s", part, at, got)
		}
		at += next + 1
	}
}
