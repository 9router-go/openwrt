// Command ipkbuild assembles the OpenWrt .ipk packages for 9router-go and the
// opkg feed index that describes them.
//
// It exists because an ipk is a gzip-compressed tar wrapping two gzipped
// tarballs, and the build has to run on a maintainer's machine as well as on
// CI. Writing that in Go needs no `tar` binary and keeps the package layout in
// one place that both `make ipk` and the release workflow use.
//
// Output, one directory per OpenWrt architecture so the same tree can be
// published as an opkg feed:
//
//	dist/ipk/<openwrt-arch>/9router-go_<version>_<openwrt-arch>.ipk
//	dist/ipk/<openwrt-arch>/luci-app-9router-go_<version>_all.ipk
//	dist/ipk/<openwrt-arch>/Packages
//	dist/ipk/<openwrt-arch>/Packages.gz
//
// One Go binary is published under every architecture name whose opkg would
// otherwise refuse it: a Go build with CGO disabled is generic for its GOARCH,
// so the same arm64 file is correct for aarch64_cortex-a53 (18.06 ipq807x) and
// for aarch64_generic (armvirt). opkg compares the Architecture field against
// the device's DISTRIB_ARCH and nothing else, so the aliases have to be spelled
// out per architecture name.
//
// Package layout:
//
//	/usr/libexec/9router-go/9router-go   package-owned binary (squashfs, read-only)
//	/usr/bin/9router-go                  wrapper that execs the runtime copy
//	/usr/bin/9router-go-{feed,backup,healthcheck}
//	/etc/init.d/9router-go               procd service
//	/etc/config/9router-go               UCI config (conffile)
//	/usr/lib/lua/luci/...                LuCI page (Lua CBI, in the luci-app package)
//
// Keeping the package binary separate from the runtime copy is what lets
// self-update work on a read-only squashfs: postinst copies the package binary
// to $data_dir/bin (the launcher's preferred path, /opt/9router/bin by
// default), and the updater rewrites that copy in place. The path is the
// operator's data_dir, never a fixed /opt/9router-go: see openwrt/postinst and
// openwrt/9router-go.wrapper.
package main

import (
	"archive/tar"
	"bytes"
	"compress/gzip"
	"crypto/sha256"
	"encoding/hex"
	"flag"
	"fmt"
	"os"
	"path"
	"path/filepath"
	"regexp"
	"sort"
	"strconv"
	"strings"
	"time"
)

// tarEpoch pins every member's mtime so two builds of the same input produce
// identical bytes. An identical repackage then has an identical digest, which
// makes feed diffs meaningful.
//
// It is re-resolved from SOURCE_DATE_EPOCH at the start of run(), so the tool
// participates in reproducible-builds tooling that already exports it instead
// of inventing a second, conflicting clock.
var tarEpoch = time.Unix(defaultTarEpoch, 0)

// defaultTarEpoch is the mtime stamped on every member when nothing names one.
// Unix epoch 0 is the same constant Debian and OpenWrt use, so a build under a
// pinned epoch and one without agree.
const defaultTarEpoch int64 = 0

// resolveTarEpoch maps a SOURCE_DATE_EPOCH value onto the mtime every archive
// member carries. An empty or malformed value falls back to the default: a
// packaging run must not fail because a variable it does not own is set oddly.
func resolveTarEpoch(v string) time.Time {
	secs, err := strconv.ParseInt(strings.TrimSpace(v), 10, 64)
	if err != nil || secs < 0 {
		return time.Unix(defaultTarEpoch, 0)
	}
	return time.Unix(secs, 0)
}

// archTarget is one OpenWrt architecture name and the binary that serves it.
type archTarget struct {
	arch string
	bin  string
}

// versionShape is the whole set a -version may be drawn from: a leading
// alphanumeric, then alphanumerics, dots, pluses and hyphens.
var versionShape = regexp.MustCompile(`^[0-9A-Za-z][0-9A-Za-z.+-]*$`)

// validateVersion refuses a version that cannot name a file. The value is
// pasted into the .ipk's on-disk name and into the stanza's Filename, while
// the write path is filepath.Join, which cleans `..` out of the first and
// leaves the second spelled with it: the index then advertises an artifact
// that does not exist, and any separator reaches a raw ENOENT naming a path
// no build can produce. The check runs before anything is read or written.
func validateVersion(version string) error {
	if strings.TrimSpace(version) == "" {
		return fmt.Errorf("-version is required")
	}
	if !versionShape.MatchString(version) {
		return fmt.Errorf("-version %q is not a package version: use digits, letters, dot, plus and hyphen, e.g. 1.9.14", version)
	}
	return nil
}

// archList collects repeated -arch flags. `-arch aarch64_cortex-a53=path`
// repeated once per architecture name is the whole interface: it lets several
// names share one binary without inventing a second mapping table to keep in
// sync with the Makefile.
type archList []archTarget

func (a *archList) String() string {
	parts := make([]string, 0, len(*a))
	for _, t := range *a {
		parts = append(parts, t.arch+"="+t.bin)
	}
	return strings.Join(parts, ",")
}

func (a *archList) Set(v string) error {
	arch, bin, ok := strings.Cut(v, "=")
	if !ok || strings.TrimSpace(arch) == "" || strings.TrimSpace(bin) == "" {
		return fmt.Errorf("want <openwrt-arch>=<binary path>, got %q", v)
	}
	*a = append(*a, archTarget{arch: strings.TrimSpace(arch), bin: strings.TrimSpace(bin)})
	return nil
}

// elfExpect is the ELF identity an OpenWrt architecture requires. opkg checks
// only the Architecture field, so a package labelled for a 32-bit target that
// carries a 64-bit binary installs cleanly and then dies at exec with "Exec
// format error": the router never gets a running gateway, and nothing in the
// package says why. The mapping below is the asset each name must be; an
// `-arch` name outside it is not checked.
type elfExpect struct {
	class   byte
	machine uint16
	desc    string
}

const (
	elfClass32 = 1
	elfClass64 = 2

	// e_type values. ET_NONE (0) is a header with no object at all, and
	// ET_REL (1) is a relocatable object: `go build -o x` without linking
	// produces one, and it carries the right class and machine while the
	// kernel refuses to exec it ("Exec format error" is what a package
	// holding one dies with on the router).
	etNone = 0
	etRel  = 1
	etExec = 2
	etDyn  = 3

	// EI_DATA. Every architecture this tool packages is little-endian, so
	// any other value means the header's own multi-byte fields are read as
	// the wrong numbers: e_machine comes out byte-swapped and the guard
	// validates a machine number the payload does not have.
	elfData2LSB = 1

	emI386    = 3
	emARM     = 40
	emX8664   = 62
	emAArch64 = 183
)

var archELFIdentity = map[string]elfExpect{
	"x86_64":                    {elfClass64, emX8664, "64-bit x86 (x86-64)"},
	"i386_pentium4":             {elfClass32, emI386, "32-bit x86 (i386)"},
	"aarch64_generic":           {elfClass64, emAArch64, "64-bit ARM (aarch64)"},
	"aarch64_cortex-a53":        {elfClass64, emAArch64, "64-bit ARM (aarch64)"},
	"aarch64_cortex-a72":        {elfClass64, emAArch64, "64-bit ARM (aarch64)"},
	"arm_cortex-a7_neon-vfpv4":  {elfClass32, emARM, "32-bit ARM (armv7)"},
	"arm_cortex-a9_vfpv3":       {elfClass32, emARM, "32-bit ARM (armv7)"},
	"arm_cortex-a9_vfpv3-d16":   {elfClass32, emARM, "32-bit ARM (armv7)"},
	"arm_cortex-a15_neon-vfpv4": {elfClass32, emARM, "32-bit ARM (armv7)"},
}

// archNameShape is the shape every OpenWrt architecture name carries: a
// letter or digit, then letters, digits, '.', '_', '+' or '-'. The name is
// a path component (the output directory), part of the .ipk filename and
// the feed index's Architecture field, so a value carrying any other byte
// is not one this tool can package: a name with a '/' or '..' writes
// outside -out, and a space breaks the feed stanza. Case-insensitive
// because the opkg names are lowercase but a Makefile parameter is not
// guaranteed to be.
var archNameShape = regexp.MustCompile(`(?i)^[a-z0-9][a-z0-9._+-]*$`)

// validateBinaryForArch rejects a payload the declared architecture cannot
// execute. The ELF header is what is read, not the file name: the Makefile
// maps OpenWrt names to upstream asset names, and that mapping is exactly
// where a 32-bit name once picked up the 64-bit `linux-arm64` binary.
func validateBinaryForArch(arch, bin string, data []byte) error {
	// The name is folded to the table's spelling before the lookup:
	// archNameShape is case-insensitive but this table is lowercase-keyed, so
	// a spelling that differed only in case passed the shape check, missed the
	// table, and its payload went entirely unread - the package built with an
	// unchecked binary under an architecture name opkg can never match.
	want, ok := archELFIdentity[strings.ToLower(arch)]
	if !ok {
		return nil
	}
	class, machine, etype, ok := elfIdentity(data)
	if !ok {
		return fmt.Errorf("%s for %s is not an ELF executable", bin, arch)
	}
	if data[5] != elfData2LSB {
		return fmt.Errorf("%s for %s is ELFDATA2%s, but every architecture this tool "+
			"packages is little-endian (ELFDATA2LSB): the header's own fields, e_machine "+
			"included, are read as the wrong numbers", bin, arch, elfDataSuffix(data[5]))
	}
	if class == want.class && machine == want.machine {
		// e_type is the one field that separates something the kernel can
		// exec from something it cannot: a relocatable object (ET_REL) and a
		// header with no object (ET_NONE) both carry the right class and
		// machine, and both install cleanly because opkg compares only the
		// Architecture field.
		if etype != etExec && etype != etDyn {
			return fmt.Errorf("%s for %s is %s, but %s needs an executable (ET_EXEC or ET_DYN)",
				bin, arch, elfTypeLabel(etype), arch)
		}
		return nil
	}
	return fmt.Errorf("%s for %s is %s, but %s needs %s",
		bin, arch, elfLabel(class, machine), arch, want.desc)
}

// elfTypeLabel names an e_type the way the ELF spec spells it, so a rejection
// message names the field the reader has to fix.
func elfTypeLabel(etype uint16) string {
	switch etype {
	case etRel:
		return "a relocatable object (ET_REL)"
	case etExec:
		return "an executable (ET_EXEC)"
	case etDyn:
		return "a shared object (ET_DYN)"
	case 4:
		return "a core dump (ET_CORE)"
	}
	return fmt.Sprintf("an ELF object with no type (e_type %d, ET_NONE)", etype)
}

func elfIdentity(data []byte) (class byte, machine, etype uint16, ok bool) {
	// e_ident is 16 bytes, e_type follows at offset 16 and e_machine at 18.
	// Every architecture this tool packages is little-endian, so no byte swap.
	if len(data) < 20 || !bytes.HasPrefix(data, []byte("\x7fELF")) {
		return 0, 0, 0, false
	}
	return data[4], uint16(data[18]) | uint16(data[19])<<8,
		uint16(data[16]) | uint16(data[17])<<8, true
}

// elfDataSuffix spells the EI_DATA value the way the ELF spec names it, so a
// rejection message names the byte the reader has to fix.
func elfDataSuffix(eiData byte) string {
	switch eiData {
	case elfData2LSB:
		return "LSB"
	case 2:
		return "MSB"
	}
	return fmt.Sprintf("%d (not a valid EI_DATA)", eiData)
}

func elfLabel(class byte, machine uint16) string {
	switch {
	case class == elfClass64 && machine == emAArch64:
		return "a 64-bit ARM executable (aarch64)"
	case class == elfClass32 && machine == emARM:
		return "a 32-bit ARM executable (armv7)"
	case class == elfClass64 && machine == emX8664:
		return "a 64-bit x86 executable (x86-64)"
	case class == elfClass32 && machine == emI386:
		return "a 32-bit x86 executable (i386)"
	}
	if class != elfClass32 && class != elfClass64 {
		return fmt.Sprintf("an ELF executable with an unrecognised class %d (machine %d)", class, machine)
	}
	bits := 32
	if class == elfClass64 {
		bits = 64
	}
	return fmt.Sprintf("a %d-bit ELF executable (machine %d)", bits, machine)
}

func main() {
	var (
		version = flag.String("version", "", "package version, e.g. 1.9.14 (required)")
		outDir  = flag.String("out", "dist/ipk", "output directory")
		srcDir  = flag.String("src", "openwrt", "packaging assets directory")
		baseURL = flag.String("base-url", "", "prefix for Packages Filename entries, e.g. a release download URL")
		arches  archList
	)
	flag.Var(&arches, "arch", "openwrt-arch=binary, repeatable (e.g. aarch64_cortex-a53=dist/bin/arm64)")
	flag.Parse()

	if err := run(*version, *outDir, *srcDir, *baseURL, arches); err != nil {
		fmt.Fprintln(os.Stderr, "ipkbuild:", err)
		os.Exit(1)
	}
}

func run(version, outDir, srcDir, baseURL string, targets []archTarget) error {
	if err := validateVersion(version); err != nil {
		return err
	}
	// The feed index is line-oriented and the URL is interpolated verbatim, so
	// any whitespace in it is an injection: a newline closes the real stanza
	// and opens one the operator never approved, which opkg reads as a second
	// package that hides this one. Rejected before the build writes anything,
	// so a malformed flag costs no artifacts.
	if strings.ContainsAny(baseURL, " 	\r\n") {
		return fmt.Errorf("-base-url %q carries whitespace; a feed index is line-oriented, so a newline injects a stanza", baseURL)
	}
	if len(targets) == 0 {
		return fmt.Errorf("no -arch given")
	}
	// Resolved once per run rather than at package init: the release
	// environment (and a test) can name the epoch, and a stale init order
	// would silently ignore it.
	tarEpoch = resolveTarEpoch(os.Getenv("SOURCE_DATE_EPOCH"))
	assets, err := loadAssets(srcDir)
	if err != nil {
		return err
	}
	maintainer, license := readMetadata(assets.controlTemplate)

	sorted := make([]archTarget, len(targets))
	copy(sorted, targets)
	sort.Slice(sorted, func(i, j int) bool { return sorted[i].arch < sorted[j].arch })
	// A repeated name is refused before any file is written: the list is
	// packed as given, so two entries with one arch name build twice into the
	// same <out>/<arch>/ directory, the second .ipk overwrites the first and
	// the last Packages rewrite hides the fact — the shipped package can
	// carry the other target's binary while the earlier validation already
	// passed for a file that is gone.
	seen := make(map[string]bool, len(sorted))
	for _, t := range sorted {
		if seen[t.arch] {
			return fmt.Errorf("-arch %q given twice; one architecture name per binary", t.arch)
		}
		seen[t.arch] = true
	}

	// One read per distinct binary, however many architecture names point at
	// it: the same 40 MB file is packed under several names, and re-reading it
	// per alias would dominate the build.
	binCache := make(map[string][]byte)
	// The main payload's gzip is shared per binary, not per arch name: see
	// dataTarMemo. One map, created per run, so nothing leaks between the
	// tests' separate runs.
	mainMemo := make(dataTarMemo)
	for _, t := range sorted {
		if _, ok := binCache[t.bin]; ok {
			continue
		}
		data, err := os.ReadFile(t.bin)
		if err != nil {
			return fmt.Errorf("read binary %s: %w", t.bin, err)
		}
		if len(data) == 0 {
			return fmt.Errorf("binary %s is empty", t.bin)
		}
		binCache[t.bin] = data
	}

	// Validate every target before writing anything: a half-written dist tree
	// is harder to reason about than a build that refused to start.
	for _, t := range sorted {
		// The arch name is a path component (the output directory), part of
		// the .ipk filename and the feed index's Architecture field, so a
		// name carrying a '/' or a space writes outside -out or breaks the
		// feed stanza. Refused whole, before any target is: the payload
		// check below can only refuse the bytes, never the name they are
		// filed under.
		if !archNameShape.MatchString(t.arch) {
			return fmt.Errorf("arch %q is not an OpenWrt architecture name (letters, digits, '.', '_', '+' or '-', starting with a letter or digit)", t.arch)
		}
		if err := validateBinaryForArch(t.arch, t.bin, binCache[t.bin]); err != nil {
			return err
		}
	}

	luci, err := buildLuciPackage(version, assets, maintainer, license)
	if err != nil {
		return err
	}

	for _, t := range sorted {
		dir := filepath.Join(outDir, t.arch)
		if err := os.MkdirAll(dir, 0o755); err != nil {
			return fmt.Errorf("create %s: %w", dir, err)
		}
		main, err := buildMainPackage(version, t.arch, t.bin, binCache[t.bin], assets, maintainer, license, mainMemo)
		if err != nil {
			return err
		}
		var built []builtPkg
		for _, p := range []pkg{main, luci} {
			b, err := p.write(dir)
			if err != nil {
				return err
			}
			built = append(built, b)
		}
		// A rebuild into an existing -out leaves the previous version's .ipk
		// beside the new index, so the directory holds two versions of the
		// package while the index describes one. `make ipk` never cleans
		// dist/, and collect-ipk-assets copies every *.ipk in the arch dir
		// into the release, so a tag pushed from a dirty tree ships two
		// versions of both packages and an index naming one.
		if err := pruneStaleIpk(dir, built); err != nil {
			return err
		}
		if err := writeIndex(dir, built, baseURL); err != nil {
			return err
		}
		for _, b := range built {
			fmt.Printf("%-24s %-24s %8.1f KiB  %s\n",
				b.meta.Name, b.meta.Arch, float64(b.size)/1024, filepath.Join(dir, b.file))
		}
	}
	return nil
}

// ---------------------------------------------------------------- metadata

// pkgMeta is everything both the control file and an opkg feed stanza need, so
// the two can never disagree about a version or a dependency.
type pkgMeta struct {
	Name          string
	Version       string
	Arch          string
	Section       string
	Priority      string
	Maintainer    string
	License       string
	Depends       string
	InstalledSize int // KiB
	Description   string
}

func (m pkgMeta) control() string {
	var b strings.Builder
	fmt.Fprintf(&b, "Package: %s\n", m.Name)
	fmt.Fprintf(&b, "Version: %s\n", m.Version)
	if m.Depends != "" {
		fmt.Fprintf(&b, "Depends: %s\n", m.Depends)
	}
	fmt.Fprintf(&b, "Source: feeds/packages/net/%s\n", m.Name)
	fmt.Fprintf(&b, "SourceName: %s\n", m.Name)
	fmt.Fprintf(&b, "License: %s\n", m.License)
	fmt.Fprintf(&b, "Section: %s\n", m.Section)
	if m.Priority != "" {
		fmt.Fprintf(&b, "Priority: %s\n", m.Priority)
	}
	fmt.Fprintf(&b, "Maintainer: %s\n", m.Maintainer)
	fmt.Fprintf(&b, "Architecture: %s\n", m.Arch)
	fmt.Fprintf(&b, "Installed-Size: %d\n", m.InstalledSize)
	fmt.Fprintf(&b, "Description: %s\n", strings.ReplaceAll(m.Description, "\n", "\n "))
	return b.String()
}

// stanza is the feed entry: the control fields opkg indexes plus the download
// facts that only exist once the file is on disk. Filename stays relative so
// one index works from any mirror; opkg resolves it against the feed URL.
func (m pkgMeta) stanza(file string, size int64, sum string) string {
	var b strings.Builder
	fmt.Fprintf(&b, "Package: %s\n", m.Name)
	fmt.Fprintf(&b, "Version: %s\n", m.Version)
	if m.Depends != "" {
		fmt.Fprintf(&b, "Depends: %s\n", m.Depends)
	}
	fmt.Fprintf(&b, "Architecture: %s\n", m.Arch)
	fmt.Fprintf(&b, "Installed-Size: %d\n", m.InstalledSize)
	fmt.Fprintf(&b, "Filename: %s\n", file)
	fmt.Fprintf(&b, "Size: %d\n", size)
	fmt.Fprintf(&b, "SHA256sum: %s\n", sum)
	fmt.Fprintf(&b, "Section: %s\n", m.Section)
	fmt.Fprintf(&b, "Description: %s\n", strings.ReplaceAll(m.Description, "\n", "\n "))
	return b.String()
}

// readMetadata takes the two fields the build must not invent: a placeholder
// maintainer is a review failure, so both come from the hand-written template.
func readMetadata(template string) (maintainer, license string) {
	maintainer = "https://github.com/luqman-v1/9router-go"
	license = "MIT"
	for _, line := range strings.Split(template, "\n") {
		switch {
		case strings.HasPrefix(line, "Maintainer:"):
			if v := strings.TrimSpace(strings.TrimPrefix(line, "Maintainer:")); v != "" {
				maintainer = v
			}
		case strings.HasPrefix(line, "License:"):
			if v := strings.TrimSpace(strings.TrimPrefix(line, "License:")); v != "" {
				license = v
			}
		}
	}
	return maintainer, license
}

// ---------------------------------------------------------------- assets

// assetFile is one file from openwrt/ and where it lands in the package.
type assetFile struct {
	src  string // relative to the packaging directory
	dest string // absolute path inside the package
	mode int64
}

// assets holds every packaging file, already read.
type assets struct {
	controlTemplate string
	scripts         []assetFile
	content         map[string][]byte // dest -> bytes
}

func loadAssets(srcDir string) (assets, error) {
	// CRLF is normalised away rather than trusted to .gitattributes: a
	// checkout on Windows with core.autocrlf=true rewrites these files, and a
	// shipped "/etc/init.d/9router-go" whose shebang is "#!/bin/sh\r" fails
	// with "not found" on the router, after install, with no useful message.
	read := func(rel string) ([]byte, error) {
		b, err := os.ReadFile(filepath.Join(srcDir, filepath.FromSlash(rel)))
		if err != nil {
			return nil, fmt.Errorf("read packaging asset %s: %w", rel, err)
		}
		// An empty asset is a truncated checkout or a half-written template,
		// and every downstream reader answers the empty string rather than
		// failing: readMetadata falls back to hardcoded maintainer/license, an
		// empty 9router-go-feed ships and is called by postinst, and the
		// package installs with a service that cannot start. Refuse here, once
		// for control.in, the init script, postinst and every LuCI file.
		if len(b) == 0 {
			return nil, fmt.Errorf("packaging asset %s is empty", rel)
		}
		return bytes.ReplaceAll(b, []byte("\r\n"), []byte("\n")), nil
	}
	var a assets
	a.content = make(map[string][]byte)

	ctl, err := read("control.in")
	if err != nil {
		return a, err
	}
	a.controlTemplate = string(ctl)

	// Every file the package ships other than the binary. Listing them here
	// means a file added to openwrt/ reaches the package by adding one line,
	// rather than by remembering to edit a tar entry as well.
	files := []assetFile{
		{src: "9router-go.init", dest: "/etc/init.d/9router-go", mode: 0o755},
		{src: "9router-go.config", dest: "/etc/config/9router-go", mode: 0o644},
		// Without this drop-in sysupgrade discards the database on every flash:
		// OpenWrt's default keep set (/lib/upgrade/keep.d/base-files-essential
		// plus a commented-out /etc/sysupgrade.conf) names nothing this package
		// owns. See the file for what is deliberately excluded.
		{src: "9router-go.keep.d", dest: "/lib/upgrade/keep.d/9router-go", mode: 0o644},
		{src: "postinst", dest: "/control/postinst", mode: 0o755},
		{src: "prerm", dest: "/control/prerm", mode: 0o755},
		{src: "9router-go.wrapper", dest: "/usr/bin/9router-go", mode: 0o755},
		{src: "9router-go-feed", dest: "/usr/bin/9router-go-feed", mode: 0o755},
		{src: "9router-go-backup", dest: "/usr/bin/9router-go-backup", mode: 0o755},
		{src: "9router-go-healthcheck", dest: "/usr/bin/9router-go-healthcheck", mode: 0o755},
		{src: "luci-app-9router-go/luasrc/controller/9router-go.lua", dest: "/usr/lib/lua/luci/controller/9router-go.lua", mode: 0o644},
		{src: "luci-app-9router-go/luasrc/model/cbi/9router-go/main.lua", dest: "/usr/lib/lua/luci/model/cbi/9router-go/main.lua", mode: 0o644},
		{src: "luci-app-9router-go/luasrc/view/9router-go/overview.htm", dest: "/usr/lib/lua/luci/view/9router-go/overview.htm", mode: 0o644},
		{src: "luci-app-9router-go/acl.json", dest: "/usr/share/rpcd/acl.d/luci-app-9router-go.json", mode: 0o644},
		{src: "luci-app-9router-go/postinst", dest: "/control/luci-postinst", mode: 0o755},
		// The removal side of the postinst's cache clearing: LuCI caches menu
		// discovery under /tmp, so removing the app without clearing those
		// files leaves its entry in the menu until a reboot, opening against a
		// controller that is gone.
		{src: "luci-app-9router-go/postrm", dest: "/control/luci-postrm", mode: 0o755},
	}
	for _, f := range files {
		b, err := read(f.src)
		if err != nil {
			return a, err
		}
		a.content[f.dest] = b
	}
	a.scripts = files
	return a, nil
}

// ---------------------------------------------------------------- packages

// memoDataTar returns the memoised tarball for a binary path, or builds and
// stores it. The bytes are shared, never mutated afterwards: every caller only
// wraps them into its own container, and copy-on-reuse would defeat the point.
func memoDataTar(memo dataTarMemo, binPath string, entries []tarEntry) ([]byte, int, error) {
	if memo != nil {
		if hit, ok := memo[binPath]; ok {
			return hit.data, hit.sizeKiB, nil
		}
	}
	data, size, err := tarGz(entries)
	if err != nil {
		return nil, 0, err
	}
	if memo != nil {
		memo[binPath] = struct {
			data    []byte
			sizeKiB int
		}{data, size}
	}
	return data, size, nil
}

// dataTarMemo memoises the main package's data tarball per binary path. The
// payload is the binary plus the main-owned scripts, so it does not depend on
// the architecture name at all: a four-architecture build used to gzip the same
// ~50 MB payload four times, and that compression is the dominant cost of the
// release job. The key is the binary path rather than the arch name because
// two arch names can point at one binary (the aarch64 aliases), and because
// two paths holding different bytes must never share a tarball.
type dataTarMemo map[string]struct {
	data    []byte
	sizeKiB int
}

func buildMainPackage(version, ipkArch, binPath string, bin []byte, a assets, maintainer, license string, memo dataTarMemo) (pkg, error) {
	var entries []tarEntry
	entries = append(entries, tarEntry{name: "./usr/libexec/9router-go/9router-go", mode: 0o755, data: bin})
	for _, f := range a.scripts {
		if ownerOf(f.dest) != ownsMain {
			continue
		}
		entries = append(entries, tarEntry{name: "." + f.dest, mode: f.mode, data: a.content[f.dest]})
	}
	dataTar, size, err := memoDataTar(memo, binPath, entries)
	if err != nil {
		return pkg{}, err
	}
	meta := pkgMeta{
		Name:       "9router-go",
		Version:    version,
		Arch:       ipkArch,
		Section:    "net",
		Priority:   "optional",
		Maintainer: maintainer,
		License:    license,
		// No trust-store dependency: 18.06 ships it as `ca-certificates`,
		// 19.07+ as `ca-bundle`, and 18.06's opkg predates the `a | b`
		// alternative syntax — it reads the whole expression as one package
		// name and refuses the install. postinst checks for a CA bundle instead
		// and warns, which is the only form that works on both releases.
		InstalledSize: size,
		Description: "AI API proxy gateway (Go port of 9router) with token savers.\n" +
			"Routes OpenAI, Anthropic and Gemini compatible traffic to 120+ providers\n" +
			"with account rotation, combos and built-in Cloudflare/Tailscale tunnels.\n" +
			"The dashboard is embedded in the binary and served on the configured port.",
	}
	controlTar, _, err := tarGz([]tarEntry{
		{name: "./control", mode: 0o644, data: withVersion([]byte(meta.control()), version)},
		{name: "./postinst", mode: 0o755, data: withVersion(a.content["/control/postinst"], version)},
		{name: "./prerm", mode: 0o755, data: withVersion(a.content["/control/prerm"], version)},
		{name: "./conffiles", mode: 0o644, data: withVersion([]byte("/etc/config/9router-go\n"), version)},
	})
	if err != nil {
		return pkg{}, err
	}
	return pkg{meta: meta, data: dataTar, control: controlTar}, nil
}

func buildLuciPackage(version string, a assets, maintainer, license string) (pkg, error) {
	var entries []tarEntry
	for _, f := range a.scripts {
		if ownerOf(f.dest) != ownsLuci {
			continue
		}
		entries = append(entries, tarEntry{name: "." + f.dest, mode: f.mode, data: a.content[f.dest]})
	}
	dataTar, size, err := tarGz(entries)
	if err != nil {
		return pkg{}, err
	}
	meta := pkgMeta{
		Name:       "luci-app-9router-go",
		Version:    version,
		Arch:       "all",
		Section:    "luci",
		Priority:   "optional",
		Maintainer: maintainer,
		License:    license,
		// luci-base only, deliberately: this is a Lua CBI app, which is what
		// OpenWrt 18.06 and 19.07 run natively. On 21.02 and later the Lua LuCI
		// compatibility layer is a separate package (luci-compat) that is not
		// present on 18.06, so depending on it would make the package
		// uninstallable on the oldest release this supports. The postinst names
		// the missing package on a stock 21.02+ image instead.
		Depends:       "luci-base",
		InstalledSize: size,
		Description: "LuCI support for 9router-go.\n" +
			"Status, start/stop/restart and the UCI settings for the 9router-go\n" +
			"gateway, without opening the gateway's own dashboard on another port.",
	}
	controlTar, _, err := tarGz([]tarEntry{
		{name: "./control", mode: 0o644, data: withVersion([]byte(meta.control()), version)},
		{name: "./postinst", mode: 0o755, data: withVersion(a.content["/control/luci-postinst"], version)},
		{name: "./postrm", mode: 0o755, data: withVersion(a.content["/control/luci-postrm"], version)},
	})
	if err != nil {
		return pkg{}, err
	}
	return pkg{meta: meta, data: dataTar, control: controlTar}, nil
}

// pkgOwner says which package a packaging file belongs to. Without it the
// filter is an ad-hoc prefix check duplicated in two builders, and the ACL file
// (a LuCI file living under /usr/share/rpcd/) landed in the main package.
type pkgOwner int

const (
	ownsMain pkgOwner = iota
	ownsLuci
	ownsControl // control.tar.gz member, not a data.tar.gz file
)

// ownerOf is where a file's owner is decided, once.
func ownerOf(dest string) pkgOwner {
	switch {
	case strings.HasPrefix(dest, "/control/"):
		return ownsControl
	case strings.HasPrefix(dest, "/usr/lib/lua/"),
		strings.Contains(dest, "/rpcd/acl.d/"):
		return ownsLuci
	default:
		return ownsMain
	}
}

// withVersion substitutes the package version into a script. postinst needs it
// to tell an opkg upgrade (which must win) from a same-version reinstall. Every
// control-archive member goes through it, not postinst alone: a member added
// later that wants the version would otherwise ship the literal placeholder,
// and nothing downstream can tell that from a working install.
func withVersion(script []byte, version string) []byte {
	return bytes.ReplaceAll(script, []byte("@VERSION@"), []byte(version))
}

// ---------------------------------------------------------------- archive

type pkg struct {
	meta    pkgMeta
	data    []byte
	control []byte
}

type builtPkg struct {
	meta pkgMeta
	file string
	size int64
	sum  string
}

// write emits the ipk and returns the facts the feed index needs.
func (p pkg) write(dir string) (builtPkg, error) {
	file := fmt.Sprintf("%s_%s_%s.ipk", p.meta.Name, p.meta.Version, p.meta.Arch)
	blob, err := writeIpk([]ipkMember{
		{name: "debian-binary", data: []byte("2.0\n")},
		{name: "control.tar.gz", data: p.control},
		{name: "data.tar.gz", data: p.data},
	})
	if err != nil {
		return builtPkg{}, fmt.Errorf("assemble %s: %w", file, err)
	}
	if err := os.WriteFile(filepath.Join(dir, file), blob, 0o644); err != nil {
		return builtPkg{}, fmt.Errorf("write %s: %w", file, err)
	}
	sum := sha256.Sum256(blob)
	return builtPkg{meta: p.meta, file: file, size: int64(len(blob)), sum: hex.EncodeToString(sum[:])}, nil
}

// pruneStaleIpk removes the .ipk files this build's own packages superseded:
// the same package name under an older version. Nothing else in the directory
// is touched — a directory holding another project's packages keeps them.
func pruneStaleIpk(dir string, built []builtPkg) error {
	entries, err := os.ReadDir(dir)
	if err != nil {
		return fmt.Errorf("read %s: %w", dir, err)
	}
	fresh := make(map[string]bool, len(built))
	owned := make([]string, 0, len(built))
	for _, b := range built {
		fresh[b.file] = true
		owned = append(owned, b.meta.Name+"_")
	}
	for _, e := range entries {
		name := e.Name()
		if !strings.HasSuffix(name, ".ipk") || fresh[name] {
			continue
		}
		for _, prefix := range owned {
			if strings.HasPrefix(name, prefix) {
				if err := os.Remove(filepath.Join(dir, name)); err != nil {
					return fmt.Errorf("remove superseded %s: %w", name, err)
				}
				break
			}
		}
	}
	return nil
}

func writeIndex(dir string, pkgs []builtPkg, baseURL string) error {
	var b strings.Builder
	for i, p := range pkgs {
		if i > 0 {
			b.WriteString("\n")
		}
		// The .ipk files are release assets, not siblings of this index: the
		// index is small enough to publish on Pages, while a 20 MB binary per
		// architecture per release is not. opkg accepts an absolute Filename,
		// so one index published once points at every release.
		filename := p.file
		if baseURL != "" {
			filename = strings.TrimSuffix(baseURL, "/") + "/" + p.file
		}
		b.WriteString(p.meta.stanza(filename, p.size, p.sum))
	}
	idx := []byte(b.String())
	// Both files are staged beside their destination and renamed only after
	// both writes succeeded. Written one after the other in place, a failure
	// on the second leaves Packages.gz describing the previous build beside
	// the new plain index: opkg reads the .gz, sees no update, and a feed that
	// has one appears to have none - the failure the equality assertion in the
	// test names, which only ever ran on the happy path.
	plain := filepath.Join(dir, "Packages")
	gz := filepath.Join(dir, "Packages.gz")
	if err := writeFile(plain+".tmp", idx, 0o644); err != nil {
		return fmt.Errorf("write Packages: %w", err)
	}
	if err := writeFile(gz+".tmp", gzipBytes(idx), 0o644); err != nil {
		os.Remove(plain + ".tmp")
		return fmt.Errorf("write Packages.gz: %w", err)
	}
	if err := os.Rename(plain+".tmp", plain); err != nil {
		os.Remove(gz + ".tmp")
		return fmt.Errorf("replace Packages: %w", err)
	}
	if err := os.Rename(gz+".tmp", gz); err != nil {
		return fmt.Errorf("replace Packages.gz: %w", err)
	}
	return nil
}

type tarEntry struct {
	name string
	mode int64
	data []byte
}

// tarHeader builds the one header shape every archive this tool writes uses.
// Nothing the build host knows reaches it: ownership is root, user and group
// names are empty, and the mtime is tarEpoch. A header carrying a build-user's
// uid, or the mtime of the downloaded binary, is what makes two builds of the
// same tag differ byte for byte — and what makes a release asset impossible
// to re-verify against a local rebuild.
func tarHeader(name string, typeflag byte, mode, size int64) *tar.Header {
	return &tar.Header{
		Name:     name,
		Typeflag: typeflag,
		Mode:     mode,
		Size:     size,
		ModTime:  tarEpoch,
		Uid:      0,
		Gid:      0,
		Uname:    "",
		Gname:    "",
	}
}

// tarGz builds a gzipped tar and reports the uncompressed size in KiB, which is
// what Installed-Size means. Directory members are synthesised so the archive
// also extracts with a plain `tar -xf`, not only through opkg.
func tarGz(entries []tarEntry) ([]byte, int, error) {
	// Written in name order, never in the order the caller built the list:
	// entry order is archive bytes, and a list reordered by a refactor must
	// not change the artifact.
	sorted := make([]tarEntry, len(entries))
	copy(sorted, entries)
	sort.Slice(sorted, func(i, j int) bool { return sorted[i].name < sorted[j].name })

	var buf bytes.Buffer
	zw := gzip.NewWriter(&buf)
	tw := tar.NewWriter(zw)

	seen := make(map[string]bool, len(sorted))
	memorySize := 0
	for _, e := range sorted {
		for _, dir := range missingParents(e.name, seen) {
			// Directory members carry the same "./" prefix as the files: an
			// archive that mixes "usr/" and "./usr/bin/x" extracts correctly
			// with GNU tar but produces a second, empty tree with a strict
			// reader, and opkg's extraction is the strict one that matters.
			name := dir + "/"
			if strings.HasPrefix(e.name, "./") {
				name = "./" + name
			}
			if err := tw.WriteHeader(tarHeader(name, tar.TypeDir, 0o755, 0)); err != nil {
				return nil, 0, fmt.Errorf("tar dir %s: %w", dir, err)
			}
			seen[dir] = true
		}
		if err := tw.WriteHeader(tarHeader(e.name, tar.TypeReg, e.mode, int64(len(e.data)))); err != nil {
			return nil, 0, fmt.Errorf("tar header %s: %w", e.name, err)
		}
		if _, err := tw.Write(e.data); err != nil {
			return nil, 0, fmt.Errorf("tar write %s: %w", e.name, err)
		}
		memorySize += len(e.data)
	}
	if err := tw.Close(); err != nil {
		return nil, 0, fmt.Errorf("close tar: %w", err)
	}
	if err := zw.Close(); err != nil {
		return nil, 0, fmt.Errorf("close gzip: %w", err)
	}
	return buf.Bytes(), (memorySize + 1023) / 1024, nil
}

// missingParents lists the directory members still absent for name, outermost
// first.
func missingParents(name string, seen map[string]bool) []string {
	var dirs []string
	for dir := path.Dir(name); dir != "." && dir != "/" && !seen[dir]; dir = path.Dir(dir) {
		dirs = append([]string{dir}, dirs...)
	}
	return dirs
}

type ipkMember struct {
	name string
	data []byte
}

// writeFile is the seam the index test drives: every index write goes through
// it, so a failure on the second of the pair can be simulated and the previous
// pair proven untouched.
var writeFile = os.WriteFile

// writeIpk encodes the package container OpenWrt's opkg actually reads: a
// gzip'd tar holding debian-binary, control.tar.gz and data.tar.gz, members
// named with the "./" prefix the official packages use. It is deliberately not
// an `ar` archive. opkg 2022-02-24 — what 18.06.9 and 23.05.5 both ship —
// answers "Malformed package file" to an ar container, which is what this
// builder wrote until the format was checked against real images; every
// package downloaded from an official OpenWrt feed is the tarball below.
func writeIpk(members []ipkMember) ([]byte, error) {
	var buf bytes.Buffer
	zw := gzip.NewWriter(&buf)
	tw := tar.NewWriter(zw)
	for _, m := range members {
		hdr := tarHeader("./"+m.name, tar.TypeReg, 0o644, int64(len(m.data)))
		if err := tw.WriteHeader(hdr); err != nil {
			return nil, fmt.Errorf("ipk header %s: %w", m.name, err)
		}
		if _, err := tw.Write(m.data); err != nil {
			return nil, fmt.Errorf("ipk body %s: %w", m.name, err)
		}
	}
	if err := tw.Close(); err != nil {
		return nil, fmt.Errorf("ipk close tar: %w", err)
	}
	if err := zw.Close(); err != nil {
		return nil, fmt.Errorf("ipk close gzip: %w", err)
	}
	return buf.Bytes(), nil
}

func gzipBytes(in []byte) []byte {
	var buf bytes.Buffer
	zw := gzip.NewWriter(&buf)
	_, _ = zw.Write(in)
	_ = zw.Close()
	return buf.Bytes()
}
