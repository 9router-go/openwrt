#!/usr/bin/env bash
set -euo pipefail

# One-command release. Wraps the manual flow bump-version.sh only prints:
#
#   ./scripts/release.sh 1.9.18-exp.3     # experimental
#   ./scripts/release.sh v1.9.17          # stable (also moves version.json)
#   ./scripts/release.sh --dry-run 1.9.18-exp.3
#   ./scripts/release.sh --yes 1.9.17
#
# Steps: bump-version.sh -> changelog-merge (when fragments exist) -> commit
# "chore: bump to <ver>" -> tag v<ver> -> push branch, then the tag. The tag is
# pushed last so any tag-triggered workflow only starts once the commit carrying
# VERSION is up.
#
# Options:
#   --dry-run  run the preflight checks and print the plan, change nothing
#   --yes      skip the interactive confirmations (non-interactive runs)

DRY_RUN=false
ASSUME_YES=false
VER=""

for arg in "$@"; do
  case "$arg" in
    --dry-run) DRY_RUN=true ;;
    --yes|-y)  ASSUME_YES=true ;;
    -h|--help)
      sed -n '2,16p' "$0"; exit 0 ;;
    *)
      if [ -n "$VER" ]; then
        echo "ERROR: unexpected argument '$arg'" >&2
        exit 1
      fi
      VER="${arg#v}" ;;
  esac
done

if [ -z "$VER" ]; then
  echo "Usage: $0 [--dry-run] [--yes] <version>  e.g. $0 1.9.17  |  $0 1.9.18-exp.3" >&2
  exit 1
fi

if ! [[ "$VER" =~ ^[0-9]+\.[0-9]+\.[0-9]+(-[a-z0-9.]+)?$ ]]; then
  echo "Invalid version format: $VER (expected e.g. 1.9.17 or 1.9.18-exp.3)" >&2
  exit 1
fi

TAG="v$VER"
ROOT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT_DIR"

if ! git rev-parse --is-inside-work-tree >/dev/null 2>&1; then
  echo "ERROR: $ROOT_DIR is not a git repository" >&2
  exit 1
fi

# --- Preflight (read-only) ---------------------------------------------------

if git rev-parse -q --verify "refs/tags/$TAG" >/dev/null; then
  echo "ERROR: tag $TAG already exists. Bump to a new version instead." >&2
  exit 1
fi

# Only tracked-file changes block a release: pending .changes/ fragments and
# scratch work are untracked by design, and fragments are consumed here.
if ! git diff --quiet || ! git diff --cached --quiet; then
  echo "ERROR: you have uncommitted changes to tracked files:" >&2
  git status --porcelain | grep -v '^??' >&2 || true
  echo "Commit or stash them first." >&2
  exit 1
fi

# The tag must name a release that actually exists upstream, or `make ipk-bins`
# fails to fetch the binary a package would ship. AGENTS.md and
# docs/RELEASE-ASSETS.md both promise this refusal unconditionally, so the guard
# cannot be conditional on a tool being installed: wrapped in
# `if command -v curl`, a host without curl skipped the whole check, --dry-run
# printed the full release plan, and a tag nobody ever published reached
# `git tag` and `git push`. Refuse and name what the check protects.
if ! command -v curl >/dev/null 2>&1; then
  echo "ERROR: curl is missing, so this script cannot check that the tag exists upstream." >&2
  echo "       The preflight verifies $TAG is a published luqman-v1/9router-go release," >&2
  echo "       because make ipk-bins downloads its 9router-go-<goos>-<goarch> assets from it." >&2
  echo "       Install curl, or check the release by hand:" >&2
  echo "         curl -fsSL https://api.github.com/repos/luqman-v1/9router-go/releases/tags/$TAG" >&2
  exit 1
fi
URL="https://api.github.com/repos/luqman-v1/9router-go/releases/tags/$TAG"
# Unauthenticated API calls share the caller IP's 60/hour budget and answer
# 403 on a busy CI runner, which is indistinguishable here from a missing
# tag. Use the token when one is exported; a local run without one still
# works as long as the budget is not exhausted.
AUTH=()
TOKEN="${GH_TOKEN:-${GITHUB_TOKEN:-}}"
if [ -n "$TOKEN" ]; then
  AUTH=(-H "Authorization: Bearer $TOKEN")
fi
if ! curl -fsSL "${AUTH[@]}" "$URL" >/dev/null; then
  echo "ERROR: no luqman-v1/9router-go release tagged $TAG." >&2
  echo "       make ipk-bins downloads its 9router-go-<goos>-<goarch> assets," >&2
  echo "       so a package cannot be built against a tag that does not exist." >&2
  exit 1
fi
UPSTREAM_CHECK="release $TAG exists upstream"

BRANCH="$(git branch --show-current)"
IS_PRERELEASE=false
CHANNEL="stable"
if [[ "$VER" == *-* ]]; then
  IS_PRERELEASE=true
  CHANNEL="experimental"
fi

# A name under .changes/*.md the Go reader cannot fold — a directory, or a
# file that cannot be read — used to plan a `make changelog-merge` that
# answered "no fragments to merge" and exited 1 after bump-version.sh had
# already rewritten VERSION and version.json. Refuse it by name instead, so
# the tree is neither half-bumped nor released with an entry nothing folded.
check_fragments() {
  local f name
  for f in .changes/*.md; do
    [ -e "$f" ] || continue
    name=$(basename "$f")
    [ "$name" = "README.md" ] && continue
    if [ ! -f "$f" ] || [ ! -r "$f" ]; then
      echo "ERROR: .changes/$name is not a readable file:" >&2
      echo "       the changelog reader cannot fold it; remove or rename the entry." >&2
      exit 1
    fi
  done
}
check_fragments

has_pending_fragments() {
  local f
  for f in .changes/*.md; do
    [ -e "$f" ] || return 1
    [ "$(basename "$f")" = "README.md" ] && continue
    # Count only what the Go reader folds: a file whose body is not blank. A
    # zero-byte or whitespace-only fragment folds to nothing, so it must not
    # plan a fold.
    grep -q '[^[:space:]]' "$f" && return 0
  done
  return 1
}

echo "Release plan:"
echo "  version:  $VER ($CHANNEL channel)"
echo "  tag:      $TAG"
echo "  branch:   $BRANCH"
echo "  upstream: $UPSTREAM_CHECK"
if [ "$IS_PRERELEASE" = true ]; then
  echo "  files:    VERSION"
  echo "            (version.json untouched — keeps advertising the newest stable)"
else
  echo "  files:    VERSION, version.json"
fi
echo "  changelog: $(has_pending_fragments && echo 'fold pending fragments' || echo 'no pending fragments, skipped')"
echo "  commit:    chore: bump to $VER"
echo "  push:      origin $BRANCH, then $TAG"
echo ""

# A tag pushed from a non-main branch still fires any tag-triggered workflow,
# so this warns rather than blocks, but it must be a deliberate choice.
if [ "$BRANCH" != "main" ] && [ "$ASSUME_YES" = false ] && [ "$DRY_RUN" = false ]; then
  echo "NOTE: you are on '$BRANCH', not 'main'. The tag will be cut from here."
  read -r -p "Continue? [y/N] " REPLY || REPLY=""
  if ! [[ "$REPLY" =~ ^[Yy]$ ]]; then
    echo "Aborted."
    exit 1
  fi
fi

if [ "$DRY_RUN" = true ]; then
  echo "Dry run — nothing was changed."
  exit 0
fi

# --- Execute ------------------------------------------------------------------

# 1. Version bump: VERSION, and version.json for a stable bump. bump-version.sh
#    owns the sed/BSD-sed quirks and the prerelease guard. Invoked through
#    bash so a checkout that lost the executable bit (a Windows clone, see the
#    guard in build-ipk.yml) still runs it.
bash ./scripts/bump-version.sh "$VER"

# 2. Changelog: fold pending fragments under "## [$TAG]". Skipped when there is
#    nothing to fold.
if has_pending_fragments; then
  make changelog-merge TAG="$TAG"
else
  echo "No pending .changes/ fragments — skipping changelog-merge."
fi

# 3. Commit exactly the release files. -A so cleared fragments stage as deletions.
git add -A -- VERSION version.json CHANGELOG.md .changes/ scripts/release.sh
git commit -m "chore: bump to $VER"

# 4. Tag.
git tag "$TAG"

# 5. Push — branch first, tag last, so a tag-triggered workflow never sees the
#    tag before the commit that carries the matching VERSION.
if [ "$ASSUME_YES" = false ]; then
  read -r -p "Push $BRANCH and $TAG to origin? [y/N] " REPLY || REPLY=""
  if ! [[ "$REPLY" =~ ^[Yy]$ ]]; then
    echo "Stopped before push. Commit and tag are local:"
    echo "  git push origin $BRANCH && git push origin $TAG"
    exit 0
  fi
fi

git push origin "$BRANCH"
git push origin "$TAG"

echo ""
echo "Done. $TAG pushed."
echo "  release:  https://github.com/9router-go/openwrt/releases/tag/$TAG"