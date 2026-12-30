# 9router-go OpenWrt packaging.
#
# This repo builds the OpenWrt packages and the opkg feed index. The Go source
# tree lives in https://github.com/luqman-v1/9router-go and is consumed as a
# release artifact: the binary is downloaded for each architecture the package
# targets, so a package and a feed entry always name the binary a user can
# actually fetch. Building the gateway from source here is deliberately not
# allowed — it is how a feed entry ends up naming a build nobody published.
#
#   make ipk                       build every architecture into dist/ipk/
#   make ipk OPENWRT_VERSION=23.05.6   one release's arch set into dist/ipk/23.05.6/
#   make ipk-all                   every release in OPENWRT_VERSIONS
#   make ipk IPK_ARCHES='x86_64=…' build one, for a local check
#   make test                      the ipkbuild unit tests
#   make changelog-merge TAG=v1.9.11   fold .changes/ fragments into CHANGELOG.md
#   make version                    show the gateway release this tree targets
#
# VERSION is the gateway release these packages name: `make ipk-bins` downloads
# the `v$(VERSION)` release assets, so a package and a feed entry always name a
# binary a user can actually fetch. It comes from the VERSION file first and from
# the release tag only as a fallback, because `git describe --tags --always`
# degrades to a commit SHA on an untagged checkout and a SHA in that URL is a
# 404. `version.json` names the same release on the stable channel and is left
# alone by an experimental bump (scripts/bump-version.sh, scripts/release.sh).

SHELL := /bin/sh

# VERSION precedence: the VERSION file wins over `git describe`.
#
# This is the deliberate order. `git describe --tags --always` falls back to a
# commit SHA when the checkout has no tag, and `make ipk-bins` turns that value
# straight into a release URL:
#
#   https://github.com/luqman-v1/9router-go/releases/download/v$(VERSION)/9router-go-<goos>-<goarch>
#
# A SHA there is a 404 that names neither the wrong file nor the fetch it came
# from ("failed to download v66b9010"). The VERSION file exists precisely to
# pin the release a checkout names, so it is read first and `git describe` is
# only the fallback for a tree without one. `VERSION=` on the command line still
# overrides both, for reproducing an older release.
VERSIONFILE := $(shell cat VERSION 2>/dev/null)
ifneq ($(strip $(VERSIONFILE)),)
VERSION := $(strip $(VERSIONFILE))
else
VERSION ?= $(shell git describe --tags --always 2>/dev/null)
ifeq ($(VERSION),)
VERSION := 1.0.0
endif
endif

# changelog-merge — fold the pending .changes/ fragments into CHANGELOG.md
#
# Per-PR fragments exist because a shared `## [Unreleased]` section is the most
# contested hunk in any repository: two PRs landing in the same window collide
# there, and GitHub's web merge button ignores .gitattributes merge drivers, so
# no setting merges them automatically. A per-PR fragment is a new unique file,
# so two concurrent PRs never share a line.
#
# Run it once per release, after scripts/bump-version.sh has established the
# version. The tag must be bracket-free: the release page's notes are extracted
# by awk-matching `## [<tag>]`.

.PHONY: all ipk ipk-all ipk-bins test clean help changelog-merge version

## changelog-merge — file .changes/ fragments into CHANGELOG.md under TAG
changelog-merge:
	@test -n "$(TAG)" || { echo "TAG is required: make changelog-merge TAG=v1.9.11"; exit 1; }
	go run ./cmd/changelog-merge --tag "$(TAG)"

## version — the gateway release this tree targets (VERSION and version.json)
# A missing VERSION or version.json used to print the raw `cat`/`grep` error and
# an empty field while the target still exited 0, so the diagnostic reported
# success on the two fields a release depends on. Each read now answers
# `(missing)` instead.
version:
	@echo "VERSION:      $$(cat VERSION 2>/dev/null || echo '(missing)')"
	@echo "manifest:     $$(test -f version.json && grep -o '"latestVersion": *"[^"]*"' version.json | cut -d'"' -f4 || echo '(missing)')"
	@echo "tag derived:  $$(printf 'v%s' "$$(cat VERSION 2>/dev/null || echo '(missing)')")"

9ROUTER_GO_REPO ?= https://github.com/luqman-v1/9router-go
# IPK_ARCHES maps "<openwrt-arch>=<release asset suffix>".
#
# The suffix is the **release asset name**, not a GOOS/GOARCH pair: upstream
# publishes `9router-go-linux-amd64` and `9router-go-linux-arm64`, so a value
# like `linux/amd64` builds a URL
# `.../releases/download/v$(VERSION)/9router-go-linux/amd64` that 404s. `linux/amd64`
# was the default until it was caught by the first CI run of a PR branch, whose
# error named neither the file nor the fetch it came from.
#
# Only architectures a published asset can serve are listed. The 32-bit ARM
# names (`arm_cortex-*`) are deliberately absent: `9router-go-linux-arm64` is a
# 64-bit executable, and mapping a 32-bit OpenWrt name onto it produced a
# package opkg installed and the router could not exec. There is no `linux-arm`
# asset to use instead; publish the name again when upstream ships one.
# ipkbuild reads the ELF class and refuses a mismatch, so the mapping cannot
# silently come back.
IPK_ARCHES ?= x86_64=linux-amd64 aarch64_generic=linux-arm64 \
              aarch64_cortex-a53=linux-arm64 aarch64_cortex-a72=linux-arm64
IPK_BIN_DIR := dist/ipk-bin
# Empty by default: relative Filename entries, which is what a local
# `make ipk` serves (docs/OPENWRT.md, Build). The old default pointed at the
# GitHub Pages feed, which is no longer published — an index written with it
# names 404 URLs. The release workflow passes the release download URL.
IPK_BASE_URL ?=

# OPENWRT_VERSION selects the output directory (dist/ipk/<release>/) and the CI
# matrix. The architecture set is the same for every release now that no 32-bit
# target is packaged: the mvebu/cortexa9 rename that used to split 18.06 from
# later releases was a 32-bit name.
OPENWRT_VERSION ?=
OPENWRT_VERSIONS ?= 18.06.9 19.07.10 21.02.7 22.03.7 23.05.6 24.10.8
IPK_OUT := dist/ipk$(if $(strip $(OPENWRT_VERSION)),/$(OPENWRT_VERSION))

# IPK_ARCH_ARGS is what `tools/ipkbuild` actually receives. It rewrites each
# entry's right-hand side to the PATH ipk-bins wrote, because the cache is keyed
# on the asset name and several OpenWrt architectures share one binary
# (aarch64_generic, aarch64_cortex-a53 and aarch64_cortex-a72 all name
# linux-arm64). A local path already names the file, so it is passed through.
# The right-hand side is cut at the FIRST '=', the split ipk-bins'
# `${pair#*=}` and ipkbuild's `strings.Cut` make: splitting on every '='
# (`$(word 2,$(subst =, ,…))`) answered with the segment between an entry's
# first and second one, so `x86_64=dist=a/b` was judged by its `dist` and
# rewritten to `dist/ipk-bin/dist` while the shell read the operator's whole
# value. A suffix no release asset ever carries is a path spelling or one the
# ipk-bins guard refuses, and neither is `dist/ipk-bin/`: both are handed on
# whole, the way the operator typed them.
ipk_arch_rhs = $(patsubst $(word 1,$(subst =, ,$(1)))=%,%,$(1))

IPK_ARCH_ARGS = $(foreach p,$(IPK_ARCHES), \
	$(if $(or $(findstring =,$(call ipk_arch_rhs,$(p))), \
			$(filter /% ./% dist/%,$(call ipk_arch_rhs,$(p)))), \
		$(p), \
		$(word 1,$(subst =, ,$(p)))=$(IPK_BIN_DIR)/$(call ipk_arch_rhs,$(p))))

all: ipk

help:
	@echo "targets: ipk ipk-all ipk-bins test clean help changelog-merge version"

# ipk-bins downloads the release binary for every GOOS/GOARCH pair the package
# needs. The download is cached in dist/ipk-bin so a second run does not fetch
# it again, and a missing download fails the build rather than silently
# packaging a stale or absent binary. Every downloaded asset is verified
# against the release's published SHA256SUMS.txt: `curl -fsSL` fails on an
# HTTP error but not on a truncated body, and a cache left over from another
# VERSION used to be repackaged under the new version's name.
#
# No `#` comments inside the recipe itself: `make` hands every backslash-
# continued line to the shell, so a `#` there is *executed*, not a comment — a
# comment added that way makes the shell run the words and fails the build.
#
# The asset guard: the right-hand side of each IPK_ARCHES entry is a release
# asset NAME. `linux/amd64` — a GOOS/GOARCH pair — has no asset
# (`9router-go-linux/amd64` is a 404) and the default list carried it until a CI
# run exposed it. A path is also accepted for a local binary, but only one of
# `/*`, `dist/*` or `./*` — something the caller actually built.
#
# The RHS is cut at the FIRST '=' (`${pair#*=}`), the same split
# IPK_ARCH_ARGS's `$(patsubst …=%,%,…)` cut above makes and the same one
# tools/ipkbuild's `strings.Cut(v, "=")` makes. Cutting at the last '=' instead
# (`##`) split a legal local path in half: `x86_64=dist/bin=a` answered the
# guard with `a`, so a path the operator built was refused as an asset name
# upstream does not publish, while `make -n ipk` was handing ipkbuild the whole
# RHS. Both parsers have to read the same value out of the same entry.
ipk-bins:
	@set -e; \
	case "$(VERSION)" in \
		''|*[!0-9A-Za-z.+-]*) echo "VERSION '$(VERSION)' is not a release version (no slashes, colons or spaces)" >&2; exit 1 ;; \
	esac; \
	if ! git rev-parse -q --verify "v$(VERSION)" >/dev/null 2>&1 && \
	   [ ! -f VERSION ] ; then \
		echo "VERSION '$(VERSION)' looks like a git sha, not a release tag:" >&2; \
		echo "  make ipk-bins downloads v$(VERSION) from $(9ROUTER_GO_REPO), and that 404s" >&2; \
		echo "  set VERSION=<release> or pin it in the VERSION file" >&2; \
		exit 1; \
	fi; \
	for pair in $(IPK_ARCHES); do \
		go=$${pair#*=}; \
		case "$$go" in \
			/*|dist/*|./*) continue ;; \
			linux-amd64|linux-arm64|linux-amd64-noavx) ;; \
			*/*) echo "IPK_ARCHES value '$$go' is neither a release asset name nor a path." >&2; \
			   echo "Asset names: linux-amd64, linux-arm64, linux-amd64-noavx" >&2; \
			   echo "Local binaries: /*, dist/* or ./ (and something must have built them)." >&2; \
			   exit 1 ;; \
			*) echo "IPK_ARCHES names release asset '$$go', which upstream does not publish." >&2; \
			   echo "Valid: linux-amd64, linux-arm64, linux-amd64-noavx" >&2; \
			   echo "The suffix is a release asset name, not a GOOS/GOARCH pair:" >&2; \
			   echo "  9router-go-linux/amd64 does not exist; 9router-go-linux-amd64 does." >&2; \
			   exit 1 ;; \
		esac; \
	done; \
	mkdir -p "$(IPK_BIN_DIR)"; \
	sums=$(IPK_BIN_DIR)/SHA256SUMS.txt; \
	curl -fsSL --retry 3 --retry-delay 2 -o "$$sums" \
		"$(9ROUTER_GO_REPO)/releases/download/v$(VERSION)/SHA256SUMS.txt" \
		|| { echo "failed to download SHA256SUMS.txt for v$(VERSION) from $(9ROUTER_GO_REPO)" >&2; exit 1; }; \
	for pair in $(IPK_ARCHES); do \
		target=$${pair%%=*}; go=$${pair#*=}; \
		case "$$go" in \
			/*|dist/*|./*) out="$$go"; fetched=no ;; \
			*) out=$(IPK_BIN_DIR)/$$go; fetched=yes ;; \
		esac; \
		if [ -x "$$out" ]; then \
			echo "cached  $$target  ($$go)"; \
		else \
			mkdir -p "$(IPK_BIN_DIR)" "$$(dirname "$$out")"; \
			echo "fetch  $$target  ($$go, $(VERSION))"; \
			curl -fsSL --retry 3 --retry-delay 2 -o "$$out" \
				"$(9ROUTER_GO_REPO)/releases/download/v$(VERSION)/9router-go-$$go" \
				|| { echo "failed to download v$(VERSION) for $$go from $(9ROUTER_GO_REPO)" >&2; exit 1; }; \
			chmod +x "$$out"; \
		fi; \
		if [ "$$fetched" = yes ]; then \
			if ! scripts/verify-release-checksums.sh "$$sums" "9router-go-$$go" "$$out"; then \
				echo "refetch $$target: the cached copy is from another release or the download was truncated" >&2; \
				rm -f "$$out"; \
				curl -fsSL --retry 3 --retry-delay 2 -o "$$out" \
					"$(9ROUTER_GO_REPO)/releases/download/v$(VERSION)/9router-go-$$go" \
					|| { echo "failed to download v$(VERSION) for $$go from $(9ROUTER_GO_REPO)" >&2; exit 1; }; \
				chmod +x "$$out"; \
				scripts/verify-release-checksums.sh "$$sums" "9router-go-$$go" "$$out"; \
			fi; \
		fi; \
	done

# The download cache is keyed on the ASSET name, not the OpenWrt architecture,
# because several architecture names share one binary: aarch64_generic,
# aarch64_cortex-a53 and aarch64_cortex-a72 all name linux-arm64. Keyed on the
# architecture, each one overwrote the single file ipkbuild reads and the build
# failed with "read binary linux-amd64: no such file". The `-arch` list is
# rewritten so ipkbuild's right-hand side is the real path of the file it opens.
ipk: ipk-bins
	go run ./tools/ipkbuild -out "$(IPK_OUT)" -version "$(VERSION)" \
		$(foreach a,$(IPK_ARCH_ARGS),-arch $(a)) \
		-base-url "$(IPK_BASE_URL)"

# Every release in OPENWRT_VERSIONS, each into dist/ipk/<release>/. The binary
# download is cached in dist/ipk-bin, so the second release reuses it.
ipk-all:
	@set -e; for v in $(OPENWRT_VERSIONS); do \
		echo "== OpenWrt $$v =="; \
		$(MAKE) --no-print-directory ipk OPENWRT_VERSION=$$v; \
	done

test:
	go test ./...

clean:
	rm -rf dist