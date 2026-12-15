package main

import (
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"testing"
)

// buildBinary compiles the command the Makefile runs, so the assertions below
// exercise the exact artifact a release (`make changelog-merge TAG=...`) or the
// gateway-release workflow executes, not the in-process flag.Parse of a test.
func buildBinary(t *testing.T) string {
	t.Helper()
	bin := filepath.Join(t.TempDir(), "changelog-merge")
	out, err := exec.Command("go", "build", "-o", bin, ".").CombinedOutput()
	if err != nil {
		t.Fatalf("go build ./cmd/changelog-merge: %v\n%s", err, out)
	}
	return bin
}

// changelogRoot lays down a root where a well-formed invocation succeeds: one
// pending fragment plus a CHANGELOG.md. Without it a stray argument could be
// "caught" by the merge failing for an unrelated reason (an empty root has no
// fragments), so the control run below is what proves the stray word is what
// failed.
func changelogRoot(t *testing.T) string {
	t.Helper()
	root := t.TempDir()
	if err := os.MkdirAll(filepath.Join(root, ".changes"), 0o755); err != nil {
		t.Fatalf("mkdir .changes: %v", err)
	}
	if err := os.WriteFile(filepath.Join(root, ".changes", "300-changelog.md"),
		[]byte("- changelog-merge NArg\n"), 0o644); err != nil {
		t.Fatalf("write fragment: %v", err)
	}
	if err := os.WriteFile(filepath.Join(root, "CHANGELOG.md"),
		[]byte("# Changelog\n"), 0o644); err != nil {
		t.Fatalf("write CHANGELOG.md: %v", err)
	}
	return root
}

// TestRejectsAStrayPositionalArgument is the acceptance gate for the Makefile
// bug: the recipe handed `--tag $(TAG)` to the shell unquoted, so a tag with a
// space (`make changelog-merge TAG="v1.9.11 rc"`) arrived as two words and the
// second was dropped on the floor. The command folded the fragments under
// `## [v1.9.11]` and exited 0 — a heading for a tag nobody asked for, which
// the release page's `## [<tag>]` extraction can never find.
func TestRejectsAStrayPositionalArgument(t *testing.T) {
	bin := buildBinary(t)
	root := changelogRoot(t)

	stray := exec.Command(bin, "--tag", "v1.9.18", "stray")
	stray.Dir = root
	out, err := stray.CombinedOutput()
	if err == nil {
		t.Fatalf("expected a stray positional argument to fail, but exit 0: %s", out)
	}
	if !strings.Contains(string(out), "stray") {
		t.Errorf("the failure must name the argument it refused.\ngot: %s", out)
	}

	// The control: the same command without the stray word must succeed, so
	// the failure above can only be the leftover argument.
	clean := exec.Command(bin, "--tag", "v1.9.18")
	clean.Dir = root
	if out, err := clean.CombinedOutput(); err != nil {
		t.Fatalf("a well-formed invocation must still succeed: %v\n%s", err, out)
	}
}
