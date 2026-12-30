#!/usr/bin/env bash
# Test a built .ipk on real OpenWrt userlands through kiri.
#
# kiri (https://github.com/libracoder/kiri) speaks the Docker Engine API, so an
# OpenWrt rootfs runs as a container with procd as PID 1, ubus up, and the same
# `/etc/init.d/9router-go` path a router takes. That exercises the parts a unit
# test cannot: postinst, the procd service, the helper scripts and removal.
#
# The official `openwrt/rootfs` images cover 21.02 and later. 18.06 and 19.07
# predate that repository, so their official rootfs tarball is imported once
# (cached as a local image).
#
# 25.12 and later ship apk instead of opkg, so an .ipk cannot be installed
# there. The script detects that and reports SKIP instead of a false pass.
#
# Usage:
#   scripts/openwrt-kiri-test.sh                       # 18.06.9 19.07.10 21.02.7 22.03.7 23.05.6 24.10.8
#   scripts/openwrt-kiri-test.sh --versions "18.06.9 21.02.7"
#   scripts/openwrt-kiri-test.sh --ipk-dir dist/ipk/x86_64 --port 20130
#   scripts/openwrt-kiri-test.sh --keep                # leave containers for a look
#
# The .ipk directory must hold the x86_64 packages: the container is x86-64.
set -euo pipefail

KIRI="${KIRI:-kiri}"
DOCKER="${DOCKER:-docker}"
KIRI_CONTEXT="${KIRI_CONTEXT:-kiri}"
IPK_DIR="dist/ipk/x86_64"
VERSIONS="18.06.9 19.07.10 21.02.7 22.03.7 23.05.6 24.10.8"
PORT=20130
KEEP=0
# The releases that did not pass, space-separated, each carrying the leading
# space the FAILED line prints after its colon.
FAILED_VERSIONS=""
CONTAINERS=""

usage() {
	awk 'NR == 1 { next } /^set -euo pipefail/ { exit } { sub(/^# ?/, ""); print }' "$0"
	exit 0
}

while [ "$#" -gt 0 ]; do
	case "$1" in
		--ipk-dir) IPK_DIR="$2"; shift 2 ;;
		--versions) VERSIONS="$2"; shift 2 ;;
		--port) PORT="$2"; shift 2 ;;
		--keep) KEEP=1; shift ;;
		-h|--help) usage ;;
		*) echo "unknown option: $1 (try --help)" >&2; exit 2 ;;
	esac
done

if ! command -v "$KIRI" >/dev/null 2>&1; then
	echo "kiri not found on PATH; install it from https://github.com/libracoder/kiri" >&2
	exit 1
fi

# The package under test is the one VERSION names, not the newest-looking
# file in the directory. Glob order is lexicographic, and lexicographic order
# is not version order: '*' sorts below '_', so '9router-go_1.9.18-exp.10_…'
# sorts below '…exp.9…' and a dist dir holding both hands back exp.9 — the
# suite then reports PASS for a build nobody made. That is the same silent
# staleness postinst's runtime-version gate and vm-test's exact-filename
# contract exist to prevent, arriving here through a glob, so the filename is
# built from VERSION the same way.
want="$(cat VERSION)"
gw_ipk="$IPK_DIR/9router-go_${want}_x86_64.ipk"
luci_ipk="$IPK_DIR/luci-app-9router-go_${want}_all.ipk"
if [ ! -f "$gw_ipk" ]; then
	echo "no 9router-go_${want}_x86_64.ipk in $IPK_DIR (VERSION names $want)" >&2
	if ls "$IPK_DIR"/9router-go_*_x86_64.ipk >/dev/null 2>&1; then
		ls -1 "$IPK_DIR"/9router-go_*_x86_64.ipk >&2
	fi
	echo "a stale dist dir would be tested and reported as PASS:" >&2
	echo "  make ipk IPK_ARCHES='x86_64=linux-amd64'   # or clean $IPK_DIR" >&2
	exit 1
fi
# The LuCI package is built by the same make the gateway is, and a partial
# dist dir holding only the gateway is the common shape when one build half
# failed. Without this guard the run reaches test_version, `kiri cp` fails
# per release, opkg then fails to install an ipk that was never copied, and
# the suite ends FAILED with no line naming the missing file or the command
# that makes it — six releases of errors that name neither artifact.
if [ ! -f "$luci_ipk" ]; then
	echo "no luci-app-9router-go_${want}_all.ipk in $IPK_DIR (VERSION names $want)" >&2
	if ls "$IPK_DIR"/luci-app-9router-go_*_all.ipk >/dev/null 2>&1; then
		ls -1 "$IPK_DIR"/luci-app-9router-go_*_all.ipk >&2
	fi
	echo "a partial dist dir would be tested and reported as PASS:" >&2
	echo "  make ipk IPK_ARCHES='x86_64=linux-amd64'   # or clean $IPK_DIR" >&2
	exit 1
fi

cleanup() {
	[ "$KEEP" = 1 ] && return 0
	for c in $CONTAINERS; do
		"$KIRI" rm -f "$c" >/dev/null 2>&1 || true
	done
}
trap cleanup EXIT

# image_for prints the image to run for an OpenWrt release, pulling the official
# rootfs image when it exists and importing the official rootfs tarball when it
# does not. The import is cached under a local name, so a second run is offline.
image_for() {
	local v="$1" hub="openwrt/rootfs:x86-64-v$1" local_img="9router-go-test/openwrt:$1"
	if "$KIRI" image inspect "$hub" >/dev/null 2>&1; then
		printf '%s' "$hub"
		return 0
	fi
	if "$KIRI" pull "$hub" >/dev/null 2>&1; then
		printf '%s' "$hub"
		return 0
	fi
	if "$KIRI" image inspect "$local_img" >/dev/null 2>&1; then
		printf '%s' "$local_img"
		return 0
	fi
	local url="https://archive.openwrt.org/releases/$v/targets/x86/64/openwrt-$v-x86-64-generic-rootfs.tar.gz"
	echo "  importing $url" >&2
	if ! curl -fsSL --retry 3 --retry-delay 2 "$url" | "$DOCKER" --context "$KIRI_CONTEXT" import - "$local_img" >/dev/null; then
		return 1
	fi
	printf '%s' "$local_img"
}

wait_procd() {
	local i=0
	until "$KIRI" exec "$1" ubus call system board >/dev/null 2>&1; do
		i=$((i + 1))
		if [ "$i" -ge 30 ]; then return 1; fi
		sleep 1
	done
}

wait_health() {
	local i=0
	until "$KIRI" exec "$1" sh -c \
		"wget -qO- --timeout=2 http://127.0.0.1:$PORT/health 2>/dev/null | grep -q '\"status\":\"ok\"'"; do
		i=$((i + 1))
		if [ "$i" -ge 30 ]; then return 1; fi
		sleep 1
	done
}

# check_cmd <description> <command...> — records a pass or a failure, never
# aborts the run, so every release is reported even when one assertion fails.
# The command's output is captured and its tail printed beside a FAIL line:
# a FAIL with nothing beside it leaves the operator no reason, so the kiri
# report matches the VM suite's failed-check output
# (scripts/openwrt-vm-test.py check()).
check_cmd() {
	local desc="$1"
	shift
	local out
	if out="$("$@" 2>&1)"; then
		printf '  ok    %s\n' "$desc"
	else
		printf '  FAIL  %s\n' "$desc"
		if [ -n "$out" ]; then printf '%s\n' "$out" | tail -5; fi
		ok=0
	fi
}

test_version() {
	local v="$1" name image ok=1 out n
	name="9router-kiri-$(printf '%s' "$v" | tr '.' '-')"

	printf '\n== OpenWrt %s ==\n' "$v"
	if ! image="$(image_for "$v")"; then
		printf '  FAIL  no image for %s (no Docker Hub rootfs image and no archive tarball)\n' "$v"
		return 1
	fi
	printf '  image %s\n' "$image"

	"$KIRI" rm -f "$name" >/dev/null 2>&1 || true
	if ! "$KIRI" run -d --name "$name" --privileged "$image" /sbin/init >/dev/null; then
		printf '  FAIL  container did not start\n'
		return 1
	fi
	CONTAINERS="$CONTAINERS $name"

	if ! wait_procd "$name"; then
		printf '  FAIL  procd did not come up\n'
		return 1
	fi

	# An apk-based release cannot install an .ipk at all; that is a property of
	# the release, not a failure of the package.
	if ! "$KIRI" exec "$name" sh -c 'command -v opkg >/dev/null 2>&1'; then
		printf '  SKIP  no opkg (apk-based release; .ipk does not install here)\n'
		return 0
	fi

	printf '  release %s\n' "$("$KIRI" exec "$name" sh -c '. /etc/openwrt_release && echo "$DISTRIB_RELEASE"')"

	"$KIRI" cp "$gw_ipk" "$name:/tmp/gw.ipk" >/dev/null
	out="$("$KIRI" exec "$name" sh -c 'opkg install /tmp/gw.ipk 2>&1')"
	case "$out" in
		*"Configuring 9router-go"*) check_cmd "opkg install 9router-go" true ;;
		*)
			check_cmd "opkg install 9router-go" false
			printf '%s\n' "$out" | tail -5
			;;
	esac

	check_cmd "service reports running" "$KIRI" exec "$name" /etc/init.d/9router-go status
	check_cmd "gateway answers /health" wait_health "$name"

	n="$("$KIRI" exec "$name" sh -c 'grep -c 9router-go-healthcheck /etc/crontabs/root 2>/dev/null || true')"
	check_cmd "one healthcheck cron line" test "$n" = 1

	# `status` exits 1 when no feed is registered — that is its documented
	# "not registered" answer, not a broken helper.
	out="$("$KIRI" exec "$name" sh -c '9router-go-feed status 2>&1 || true')"
	case "$out" in
		*"not registered"*|*"src/gz 9router-go"*) check_cmd "9router-go-feed status" true ;;
		*)
			check_cmd "9router-go-feed status" false
			printf '%s\n' "$out"
			;;
	esac

	# postinst is where the cron line, the JWT secret and the data dir are
	# created; a reinstall must not duplicate any of them.
	check_cmd "reinstall from file" "$KIRI" exec "$name" sh -c 'opkg install --force-reinstall /tmp/gw.ipk >/dev/null 2>&1'
	n="$("$KIRI" exec "$name" sh -c 'grep -c 9router-go-healthcheck /etc/crontabs/root 2>/dev/null || true')"
	check_cmd "a reinstall keeps one cron line" test "$n" = 1
	check_cmd "a reinstall keeps the gateway up" wait_health "$name"

	# The rootfs image has no luci-base, so the dependency is forced: this
	# asserts where the Lua tree lands, not that LuCI is installed.
	"$KIRI" cp "$luci_ipk" "$name:/tmp/luci.ipk" >/dev/null
	check_cmd "opkg install luci-app-9router-go" "$KIRI" exec "$name" sh -c 'opkg install --force-depends /tmp/luci.ipk >/dev/null 2>&1'
	check_cmd "luci controller installed" "$KIRI" exec "$name" sh -c 'test -f /usr/lib/lua/luci/controller/9router-go.lua'

	check_cmd "opkg remove 9router-go" "$KIRI" exec "$name" sh -c 'opkg remove 9router-go >/dev/null 2>&1'
	check_cmd "removal drops the init script" "$KIRI" exec "$name" sh -c 'test ! -e /etc/init.d/9router-go'
	if "$KIRI" exec "$name" sh -c "wget -qO- --timeout=2 http://127.0.0.1:$PORT/health >/dev/null 2>&1"; then
		check_cmd "removal stops the listener" false
	else
		check_cmd "removal stops the listener" true
	fi
	check_cmd "removal keeps the database" "$KIRI" exec "$name" sh -c 'test -f /opt/9router/db/data.sqlite'
	n="$("$KIRI" exec "$name" sh -c 'grep -c 9router-go-healthcheck /etc/crontabs/root 2>/dev/null || true')"
	check_cmd "removal drops the cron line" test "$n" = 0

	return $((1 - ok))
}

printf 'ipk: %s\n' "$gw_ipk"
for v in $VERSIONS; do
	if ! test_version "$v"; then
		FAILED_VERSIONS="$FAILED_VERSIONS $v"
	fi
done

# One line per release, in the order --versions named them, so a reader sees
# which release a FAIL belongs to without scrolling past every check.
printf '\n== summary ==\n'
for v in $VERSIONS; do
	case " $FAILED_VERSIONS " in
		*" $v "*) printf '  %-10s %s\n' "$v" FAIL ;;
		*) printf '  %-10s %s\n' "$v" PASS ;;
	esac
done

if [ -n "$FAILED_VERSIONS" ]; then
	# the names carry their leading space, so the line reads "FAILED: <names>"
	printf '\nFAILED:%s\n' "$FAILED_VERSIONS" >&2
	exit 1
fi
printf '\nPASS: every release passed\n'
