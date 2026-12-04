#!/bin/sh
# verify-release-checksums.sh — check a release asset against the published
# SHA256SUMS.txt before it is packaged.
#
#   scripts/verify-release-checksums.sh <sums-file> <asset-name> <file>
#
# The upstream release publishes `SHA256SUMS.txt` beside the binaries, one
# `<sha256>  <asset-name>` line per asset. `curl -fsSL` fails on an HTTP error,
# not on a truncated body: a partial download used to land on disk and get
# packed into the .ipk, and `chmod +x` on a truncated file succeeds, so the
# package shipped a binary that failed at exec with no build error anywhere.
# The same check catches a cached binary left over from another release:
# the cache is keyed on the asset name only, so a bump used to reuse the
# previous version's file silently.
#
# Exits 0 on a match, 1 with both sums printed otherwise. No bashisms: this
# runs wherever `make ipk` does.

set -e

if [ "$#" -ne 3 ]; then
	echo "usage: verify-release-checksums.sh <sums-file> <asset-name> <file>" >&2
	exit 2
fi

sums=$1
asset=$2
file=$3

[ -f "$sums" ] || { echo "verify-release-checksums: no $sums" >&2; exit 1; }
[ -f "$file" ] || { echo "verify-release-checksums: no $file" >&2; exit 1; }

want=$(awk -v n="$asset" '$2 == n { print $1; exit }' "$sums")
[ -n "$want" ] || {
	echo "verify-release-checksums: $sums names no asset $asset" >&2
	exit 1
}

# coreutils ships sha256sum everywhere the Makefile runs; shasum covers macOS
# and openssl is the last resort. A hash tool that produces "hash  file"
# (binary mode prints an asterisk) is handled by the field cut.
if command -v sha256sum >/dev/null 2>&1; then
	got=$(sha256sum "$file" | cut -d' ' -f1)
elif command -v shasum >/dev/null 2>&1; then
	got=$(shasum -a 256 "$file" | cut -d' ' -f1)
elif command -v openssl >/dev/null 2>&1; then
	got=$(openssl dgst -sha256 -r "$file" | cut -d' ' -f1)
else
	echo "verify-release-checksums: no sha256 tool (need coreutils sha256sum, shasum or openssl)" >&2
	exit 1
fi

if [ "$got" = "$want" ]; then
	exit 0
fi

echo "verify-release-checksums: $asset checksum mismatch: got $got, want $want" >&2
exit 1