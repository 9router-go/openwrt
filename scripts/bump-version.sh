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

# A bump that is not newer than the current VERSION is a downgrade: the feed
# would advertise packages for a release users already replaced, and the
# stable manifest would move back with it. The rule is gateway-release.yml's
# comparator for the identical decision (release line / pre / expn), so the
# two cannot disagree — `sort -V` alone is not it, because it ranks
# `1.9.18-exp.6` above `1.9.18` and would skip the stable tag that
# graduates an experimental line.
CUR_VER="$(tr -d ' \r\n' < VERSION)"
core() { printf '%s' "${1%%-*}"; }
pre() { [ "$1" != "${1%%-*}" ] && echo true || echo false; }
expn() { case "${1##*-exp.}" in ''|*[!0-9]*) echo 0 ;; *) echo "${1##*-exp.}" ;; esac; }

NEWER=false
if [ "$(core "$CUR_VER")" != "$(core "$NEW_VER")" ]; then
  # Different release lines: the higher one wins.
  if [ "$(printf '%s\n%s\n' "$(core "$CUR_VER")" "$(core "$NEW_VER")" | sort -V | tail -1)" = "$(core "$NEW_VER")" ]; then
    NEWER=true
  fi
elif [ "$(pre "$CUR_VER")" = true ] && [ "$(pre "$NEW_VER")" = false ]; then
  # The stable tag that graduates this experimental line.
  NEWER=true
elif [ "$(pre "$CUR_VER")" = true ] && [ "$(pre "$NEW_VER")" = true ]; then
  # Two prereleases: the higher -exp.N wins.
  if [ "$(expn "$NEW_VER")" -gt "$(expn "$CUR_VER")" ]; then
    NEWER=true
  fi
fi
if [ "$NEWER" != true ]; then
  echo "ERROR: $NEW_VER is not newer than VERSION $CUR_VER; refusing to move the version backwards" >&2
  exit 1
fi

# A prerelease must never reach version.json: that manifest names the stable
# channel, so an experimental build named there would be offered to every
# install. The release gate refuses to run when the two are out of step; the
# point here is to keep them in step by default.
IS_PRERELEASE=false
if [[ "$NEW_VER" == *-* ]]; then
  IS_PRERELEASE=true
fi

echo "Bumping version to $NEW_VER ..."

# 1. version.json — the stable manifest, computed and verified before VERSION
#    moves. Writing VERSION first left the split state the release gate
#    rejects whenever the manifest edit failed: a new VERSION naming a
#    release the manifest does not advertise. Left untouched for an
#    experimental bump, so it keeps advertising the newest stable release.
if [ "$IS_PRERELEASE" = true ]; then
  STABLE="$(grep -o '"latestVersion": *"[^"]*"' version.json | cut -d'"' -f4)"
  echo "  -> version.json untouched (experimental build; manifest still advertises $STABLE)"
else
  # sed without -i, into a variable that is verified before it is written:
  # `command -v python3` succeeds on Windows for the Microsoft Store
  # app-execution stub, which then exits non-zero without running anything,
  # and BSD sed rejects `sed -i` without an argument — either aborted the
  # bump after VERSION had already been rewritten. Computing first also
  # means a failed edit cannot leave VERSION ahead of the manifest.
  MANIFEST="$(sed "s/\"latestVersion\": *\"[^\"]*\"/\"latestVersion\": \"$NEW_VER\"/" version.json)"
  if ! printf '%s\n' "$MANIFEST" | grep -q "\"latestVersion\": *\"$NEW_VER\""; then
    echo "ERROR: version.json would not advertise $NEW_VER:" >&2
    printf '%s\n' "$MANIFEST" >&2
    exit 1
  fi
  printf '%s\n' "$MANIFEST" > version.json
  echo "  -> version.json"
fi

# 2. VERSION file last: it is the single source every build and test reads,
#    so it moves only once the manifest it has to agree with is in place.
#    The trailing newline is part of the file: `echo -n` left VERSION without
#    one, and every tool that appends to it (an editor's save, a here-doc
#    redirect) then has to guess. `printf '%s\n'` writes it once, always.
printf '%s\n' "$NEW_VER" > VERSION
echo "  -> VERSION"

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