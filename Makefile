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
#   make ipk IPK_ARCHES='x86_64=…' build one, for a local check
#   make test                      the ipkbuild unit tests
#
# VERSION comes from the release tag by default, so a feed built by hand still
# names the release it matches. Override it to reproduce an older release.

SHELL := /bin/sh

VERSION ?= $(shell git describe --tags --always 2>/dev/null)
ifeq ($(VERSION),)
VERSION := 1.0.0
endif

9ROUTER_GO_REPO ?= https://github.com/luqman-v1/9router-go
IPK_ARCHES ?= x86_64=linux/amd64 aarch64_generic=linux/arm64 \
              aarch64_cortex-a53=linux/arm64 arm_cortex-a7=linux/arm \
              arm_cortex-a9_neon=linux/arm mipsel_24kc=linux/mipsle
IPK_BIN_DIR := dist/ipk-bin
IPK_BASE_URL ?= https://luqman-v1.github.io/9router-go/openwrt

.PHONY: all ipk ipk-bins test clean help

all: ipk

help:
	@echo "targets: ipk ipk-bins test clean"

# ipk-bins downloads the release binary for every GOOS/GOARCH pair the package
# needs. The download is cached in dist/ipk-bin so a second run does not fetch
# it again, and a missing download fails the build rather than silently
# packaging a stale or absent binary.
ipk-bins:
	@set -e; \
	for pair in $(IPK_ARCHES); do \
		target=$${pair%%=*}; go=$${pair##*=}; \
		out=$(IPK_BIN_DIR)/$$target; \
		if [ -x "$$out" ]; then \
			echo "cached  $$target " ; continue; \
		fi; \
		mkdir -p $(IPK_BIN_DIR); \
		echo "fetch  $$target  ($$go, $(VERSION))"; \
		curl -fsSL -o "$$out" \
			"$(9ROUTER_GO_REPO)/releases/download/v$(VERSION)/9router-go-$$go" \
			|| { echo "failed to download v$(VERSION) for $$go from $(9ROUTER_GO_REPO)" >&2; exit 1; }; \
		chmod +x "$$out"; \
	done

ipk: ipk-bins
	go run ./tools/ipkbuild -version "$(VERSION)" \
		$(foreach a,$(IPK_ARCHES),-arch $(a)) \
		-base-url "$(IPK_BASE_URL)"

test:
	go test ./tools/ipkbuild/

clean:
	rm -rf dist