#!/usr/bin/env bash
set -euo pipefail

# Central version bump — single source: VERSION file
#
# This repo packages a released gateway binary, so "the version" here is the
# `luqman-v1/9router-go` tag the .ipk packages name. It is kept in two places on
# purpose:
#
#   VERSION       every build and test reads this; `make ipk-bins` downloads the
#                 v<VERSION> release assets it names.
#   version.json  the stable manifest. A package built by hand or a feed index
#                 checked at a glance must not be able to advertise a build that
#                 nobody can actually fetch, so this only ever moves on a stable
#                 bump.
#
# Usage: ./scripts/bump-version.sh 1.9.17            (stable release)
#        ./scripts/bump-version.sh 1.10.0-exp.1     (experimental release)
#
# Updates: VERSION, and version.json on a stable bump only. A prerelease must
# never reach version.json: that manifest is polled for the stable channel, so
# naming an experimental build there offers it to every install.

if [ $# -ne 1 ]; then
  echo "Usage: $0 <new-version>  e.g. $0 1.9.17  |  $0 1.10.0-exp.1" >&2
  exit 1
fi

NEW_VER="$1"
if ! [[ "$NEW_VER" =~ ^[0-9]+\.[0-9]+\.[0-9]+(-[a-z0-9.]+)?$ ]]; then
  echo "Invalid version format: $NEW_VER (expected e.g. 1.9.17 or 1.10.0-exp.1)" >&2
  exit 1
fi

ROOT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT_DIR"

# A prerelease must never reach version.json: that manifest names the stable
# channel, so an experimental build named there would be offered to every
# install. The release gate refuses to run when the two are out of step; the
# point here is to keep them in step by default.
IS_PRERELEASE=false
if [[ "$NEW_VER" == *-* ]]; then
  IS_PRERELEASE=true
fi

echo "Bumping version to $NEW_VER ..."

# 1. VERSION file (single source for every build and test). The trailing
#    newline is part of the file: `echo -n` left VERSION without one, and
#    every tool that appends to it (an editor's save, a here-doc redirect)
#    then has to guess. `printf '%s\n'` writes it once, always.
printf '%s\n' "$NEW_VER" > VERSION
echo "  -> VERSION"

# 2. version.json — the stable manifest. Left untouched for an experimental
#    bump, so it keeps advertising the newest stable release.
if [ "$IS_PRERELEASE" = true ]; then
  STABLE="$(grep -o '"latestVersion": *"[^"]*"' version.json | cut -d'"' -f4)"
  echo "  -> version.json untouched (experimental build; manifest still advertises $STABLE)"
else
  # sed, not python3. `command -v python3` succeeds on Windows for the
  # Microsoft Store app-execution stub, which then exits non-zero without
  # running anything — and under `set -e` that aborted the bump after VERSION
  # had already been rewritten, leaving the manifest on the old version and the
  # release gate rejecting the tag. This path also has to work under BSD sed
  # (macOS), which rejects `sed -i` without an argument, hence the .bak dance.
  sed -i.bak "s/\"latestVersion\": *\"[^\"]*\"/\"latestVersion\": \"$NEW_VER\"/" version.json
  rm -f version.json.bak
  if ! grep -q "\"latestVersion\": *\"$NEW_VER\"" version.json; then
    echo "ERROR: version.json still does not advertise $NEW_VER:" >&2
    cat version.json >&2
    exit 1
  fi
  echo "  -> version.json"
fi

echo ""
if [ "$IS_PRERELEASE" = true ]; then
  echo "Done. $NEW_VER is an EXPERIMENTAL build."
  echo "  channel: experimental (a v$NEW_VER prerelease upstream)"
  echo "  next:    ./scripts/release.sh $NEW_VER"
  echo ""
  echo "When it graduates, bump the stable version too — that is what moves"
  echo "version.json:"
  echo "  ./scripts/bump-version.sh ${NEW_VER%%-*}"
else
  echo "Done. Version is now $NEW_VER (single source: VERSION file)"
  echo "Next: ./scripts/release.sh $NEW_VER"
  echo "Manual: git add VERSION version.json && git commit -m \"chore: bump to $NEW_VER\" && git tag v$NEW_VER"
fi