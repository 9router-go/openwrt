#!/usr/bin/env bash
set -euo pipefail

# Watches upstream's releases and keeps ONE open issue while this repository is
# behind on either channel. It never writes VERSION or version.json and never
# creates a tag or a release: ./scripts/release.sh stays the only release path,
# run by a human.
#
# Two channels, each compared with the file that actually names it:
#   stable        newest non-prerelease upstream tag  vs version.json
#   experimental  newest prerelease upstream tag      vs VERSION
# A prerelease can never be reported as stable (`version.json` is the stable
# channel and CI refuses a prerelease there), and the experimental channel
# exists because upstream publishes several `-exp.N` builds a week.
#
# Before filing, the release's `linux-amd64` and `linux-arm64` assets are read
# by range request and checked for the ELF magic, EI_CLASS=2 and e_machine
# (62 for linux-amd64, 183 for linux-arm64): upstream announces a release
# before every asset has finished uploading, and an issue naming a version
# `make ipk-bins` cannot fetch is worse than none.
#
# Usage: bash scripts/upstream-release-check.sh [--dry-run] [--upstream OWNER/REPO]
#                                               [--tag TAG] [--tag-exp TAG]
#                                               [--manifest FILE] [--packaged FILE]

UPSTREAM_REPO="${UPSTREAM_REPO:-luqman-v1/9router-go}"
MANIFEST_FILE="${MANIFEST_FILE:-version.json}"
PACKAGED_FILE="${PACKAGED_FILE:-VERSION}"
STABLE_OVERRIDE=""
EXP_OVERRIDE=""
DRY_RUN=false
TRACKER_PREFIX="Upstream release"

usage() {
	cat <<'EOF'
Watches upstream's releases and keeps one tracker issue while this repository is
behind on the stable channel (version.json) or the experimental channel
(VERSION). It never writes VERSION/version.json, never creates a tag and never
publishes.

Usage: bash scripts/upstream-release-check.sh [--dry-run] [--upstream OWNER/REPO]
                                              [--tag TAG] [--tag-exp TAG]
                                              [--manifest FILE] [--packaged FILE]

  --dry-run         print what would be filed or closed; change nothing
  --upstream REPO   upstream gateway, default luqman-v1/9router-go
  --tag TAG         check this stable tag instead of the newest one (testing)
  --tag-exp TAG     check this prerelease tag instead of the newest one (testing)
  --manifest FILE   stable channel file, default version.json
  --packaged FILE   packaged-release file, default VERSION
EOF
}

die() {
	echo "upstream-release-check: $*" >&2
	exit 1
}

while [ $# -gt 0 ]; do
	case "$1" in
	--upstream)
		[ $# -ge 2 ] || die "--upstream wants OWNER/REPO"
		UPSTREAM_REPO="$2"
		shift 2
		;;
	--tag)
		[ $# -ge 2 ] || die "--tag wants a tag name"
		STABLE_OVERRIDE="${2#v}"
		shift 2
		;;
	--tag-exp)
		[ $# -ge 2 ] || die "--tag-exp wants a tag name"
		EXP_OVERRIDE="${2#v}"
		shift 2
		;;
	--manifest)
		[ $# -ge 2 ] || die "--manifest wants a file"
		MANIFEST_FILE="$2"
		shift 2
		;;
	--packaged)
		[ $# -ge 2 ] || die "--packaged wants a file"
		PACKAGED_FILE="$2"
		shift 2
		;;
	--dry-run)
		DRY_RUN=true
		shift
		;;
	-h | --help)
		usage
		exit 0
		;;
	*)
		die "unknown argument '$1' (try --help)"
		;;
	esac
done

ROOT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT_DIR"

[ -f "$MANIFEST_FILE" ] || die "no $MANIFEST_FILE in $ROOT_DIR"
[ -f "$PACKAGED_FILE" ] || die "no $PACKAGED_FILE in $ROOT_DIR"
MANIFEST="$(grep -o '"latestVersion": *"[^"]*"' "$MANIFEST_FILE" | cut -d'"' -f4)"
PACKAGED="$(tr -d ' \r\n' <"$PACKAGED_FILE")"
[ -n "$MANIFEST" ] || die "could not read latestVersion out of $MANIFEST_FILE"
[ -n "$PACKAGED" ] || die "$PACKAGED_FILE is empty"

# `releases?per_page=100` is ordered by creation, not by version, and upstream
# keeps old lines around; the newest per channel is the highest version among
# the matching tags, so sort -V decides instead of list order.
# One 5xx must not kill the watcher, so the two one-shot `gh api` reads retry
# the way build-ipk.yml's module cache does: three attempts, two seconds apart.
RELEASES_JSON=""
for attempt in 1 2 3; do
	if RELEASES_JSON="$(gh api "repos/$UPSTREAM_REPO/releases?per_page=100")"; then
		break
	fi
	if [ "$attempt" -eq 3 ]; then
		die "could not list releases of $UPSTREAM_REPO"
	fi
	echo "  gh api failed (attempt $attempt); retrying in 2s" >&2
	sleep 2
done

newest_version() {
	local prerelease="$1"
	printf '%s' "$RELEASES_JSON" |
		jq -r --argjson want "$prerelease" \
			'[.[] | select(.draft == false and .prerelease == $want) | .tag_name] | .[]' |
		sed 's/^v//' | sort -V | tail -1
}

STABLE_VERSION="$STABLE_OVERRIDE"
[ -n "$STABLE_VERSION" ] || STABLE_VERSION="$(newest_version false)"
EXP_VERSION="$EXP_OVERRIDE"
[ -n "$EXP_VERSION" ] || EXP_VERSION="$(newest_version true)"

# is_newer CANDIDATE CURRENT: true when CANDIDATE supersedes CURRENT.
is_newer() {
	local cand="$1" ours="$2"
	[ "$cand" != "$ours" ] || return 1
	if [ "${cand%%-*}" = "${ours%%-*}" ]; then
		# A stable release supersedes the prereleases of its own version, and a
		# prerelease of the stable we already package is older than that stable.
		if [ "${ours#*-}" != "$ours" ] && [ "${cand#*-}" = "$cand" ]; then
			return 0
		fi
		if [ "${ours#*-}" = "$ours" ]; then
			return 1
		fi
	fi
	[ "$(printf '%s\n%s\n' "$ours" "$cand" | sort -V | tail -1)" = "$cand" ]
}

# assets_ok VERSION verifies both binaries are present, are 64-bit ELF and are
# built for the machine their name claims. The machine half is what keeps the
# tracker honest: tools/ipkbuild reads e_machine for the same reason
# (validateBinaryForArch), and a ppc64 or riscv64 asset standing in for
# linux-amd64 downloads cleanly and still fails `make ipk-bins`.
assets_ok() {
	local version="$1" json tmp name url magic class machine want_machine lo hi
	json=""
	for attempt in 1 2 3; do
		if json="$(gh api "repos/$UPSTREAM_REPO/releases/tags/v$version")"; then
			break
		fi
		if [ "$attempt" -eq 3 ]; then
			echo "  v$version: release not readable"
			return 1
		fi
		echo "  v$version: gh api failed (attempt $attempt); retrying in 2s" >&2
		sleep 2
	done
	tmp="$(mktemp)"
	for name in 9router-go-linux-amd64 9router-go-linux-arm64; do
		url="$(printf '%s' "$json" |
			jq -r --arg n "$name" '.assets[] | select(.name == $n) | .browser_download_url')"
		if [ -z "$url" ]; then
			echo "  v$version: no $name asset yet"
			rm -f "$tmp"
			return 1
		fi
		# Twenty bytes, not five: e_ident is 16, e_type sits at 16 and
		# e_machine at 18, and the machine pair is what the class check
		# never looks at.
		if ! curl -fsSL --retry 3 --retry-delay 2 -r 0-19 -o "$tmp" "$url"; then
			echo "  v$version: could not read the first bytes of $name"
			rm -f "$tmp"
			return 1
		fi
		magic="$(od -An -tx1 -N4 "$tmp" | tr -d ' \n')"
		class="$(od -An -tu1 -j4 -N1 "$tmp" | tr -d ' \n')"
		if [ "$magic" != "7f454c46" ] || [ "$class" != "2" ]; then
			echo "  v$version: $name is not a 64-bit ELF (magic $magic, class $class)"
			rm -f "$tmp"
			return 1
		fi
		lo="$(od -An -tu1 -j18 -N1 "$tmp" | tr -d ' \n')"
		hi="$(od -An -tu1 -j19 -N1 "$tmp" | tr -d ' \n')"
		if [ -z "$lo" ] || [ -z "$hi" ]; then
			echo "  v$version: $name is shorter than the 20-byte ELF header"
			rm -f "$tmp"
			return 1
		fi
		machine=$((lo + hi * 256))
		# A name added to the loop above without an arm here leaves
		# want_machine empty and the comparison below rejects it: an asset
		# with no stated machine defers the channel instead of passing.
		case "$name" in
		9router-go-linux-amd64) want_machine=62 ;;  # EM_X86_64
		9router-go-linux-arm64) want_machine=183 ;; # EM_AARCH64
		esac
		if [ "$machine" != "$want_machine" ]; then
			echo "  v$version: $name is a 64-bit ELF for machine $machine, but $name must be machine $want_machine"
			rm -f "$tmp"
			return 1
		fi
	done
	rm -f "$tmp"
}

BEHIND_STABLE=false
BEHIND_EXP=false
DEFERRED=false
DEFERRED_STABLE=false
DEFERRED_EXP=false
if [ -n "$STABLE_VERSION" ] && is_newer "$STABLE_VERSION" "$MANIFEST"; then
	BEHIND_STABLE=true
fi
if [ -n "$EXP_VERSION" ] && is_newer "$EXP_VERSION" "$PACKAGED"; then
	BEHIND_EXP=true
fi

# Upstream announces a release before its binaries finish uploading, so the
# channel is behind but `make ipk-bins` cannot fetch it yet. Skipping the row
# used to reset BEHIND_* to false and fall into the both-current branch, which
# closed the tracker and commented that both channels were current while
# upstream was ahead. The channel stays behind and the row is filed as
# pending: the tracker then shows upstream is ahead, and the reason the
# release cannot be packaged yet is on the issue itself.
if [ "$BEHIND_STABLE" = true ] && ! assets_ok "$STABLE_VERSION"; then
	echo "stable $STABLE_VERSION: assets not fetchable yet; filing as pending"
	DEFERRED_STABLE=true
	DEFERRED=true
fi
if [ "$BEHIND_EXP" = true ] && ! assets_ok "$EXP_VERSION"; then
	echo "experimental $EXP_VERSION: assets not fetchable yet; filing as pending"
	DEFERRED_EXP=true
	DEFERRED=true
fi

stable_suffix=""
if [ "$BEHIND_STABLE" = true ]; then
	stable_suffix=" -> behind"
	if [ "$DEFERRED_STABLE" = true ]; then stable_suffix=" -> behind, assets pending"; fi
fi
exp_suffix=""
if [ "$BEHIND_EXP" = true ]; then
	exp_suffix=" -> behind"
	if [ "$DEFERRED_EXP" = true ]; then exp_suffix=" -> behind, assets pending"; fi
fi
echo "stable:       upstream v${STABLE_VERSION:-none}, $MANIFEST_FILE $MANIFEST$stable_suffix"
echo "experimental: upstream v${EXP_VERSION:-none}, $PACKAGED_FILE $PACKAGED$exp_suffix"

TRACKER_REPO="${GITHUB_REPOSITORY:-$(gh repo view --json nameWithOwner -q .nameWithOwner)}"
# Search by title, never window the list: `--limit 100` returns the NEWEST 100
# open issues, and the tracker is the oldest by construction, so past 100 open
# issues it falls outside the window, EXISTING comes back empty and the job opens
# a second "Upstream release available" issue - the duplicate the "One tracker
# at a time" comment above claims cannot happen. GitHub's own search is not
# bounded that way, and the jq filter below still applies the prefix on top.
EXISTING="$(
	gh issue list --repo "$TRACKER_REPO" --state open \
		--search "$TRACKER_PREFIX in:title" \
		--json number,title --jq ".[] | select(.title | startswith(\"$TRACKER_PREFIX\")) | .number" |
		head -1
)"

if [ "$BEHIND_STABLE" = false ] && [ "$BEHIND_EXP" = false ] && [ "$DEFERRED" = false ]; then
	if [ -n "$EXISTING" ]; then
		if [ "$DRY_RUN" = true ]; then
			echo "dry run: would close issue #$EXISTING (both channels current)"
		else
			gh issue close "$EXISTING" --repo "$TRACKER_REPO" \
				--comment "Both channels are current: upstream stable v$STABLE_VERSION, \`$MANIFEST_FILE\` $MANIFEST, \`$PACKAGED_FILE\` $PACKAGED. Reopened as a new issue when upstream moves ahead again."
			echo "closed issue #$EXISTING"
		fi
	else
		echo "nothing to do: both channels are current"
	fi
	exit 0
fi

rows=""
label=""
if [ "$BEHIND_STABLE" = true ]; then
	stable_note=""
	if [ "$DEFERRED_STABLE" = true ]; then stable_note=" (assets pending)"; fi
	rows="$rows| stable | \`v$STABLE_VERSION\`$stable_note | \`$MANIFEST_FILE\` = \`$MANIFEST\` | \`./scripts/release.sh $STABLE_VERSION\` |
"
	label="$STABLE_VERSION (stable)"
fi
if [ "$BEHIND_EXP" = true ]; then
	exp_note=""
	if [ "$DEFERRED_EXP" = true ]; then exp_note=" (assets pending)"; fi
	rows="$rows| experimental | \`v$EXP_VERSION\`$exp_note | \`$PACKAGED_FILE\` = \`$PACKAGED\` | \`./scripts/release.sh $EXP_VERSION\` |
"
	if [ -n "$label" ]; then label="$label, "; fi
	label="$label$EXP_VERSION (experimental)"
fi

TITLE="$TRACKER_PREFIX available: $label"
BODY="$(
	cat <<EOF
Upstream has releases this repository does not package yet.

| Channel | Upstream | This repo | Command |
| --- | --- | --- | --- |
${rows}
The two channels are compared with different files: \`version.json\` is the
**stable** channel (a prerelease never goes there — CI refuses it), while
\`VERSION\` names the release the packages are built from and may be
experimental. Releasing replaces \`VERSION\`; a stable release also replaces
\`version.json\`.

A release is listed only after \`9router-go-linux-amd64\` and
\`9router-go-linux-arm64\` were fetched and confirmed 64-bit ELF executables
for their own machine, so \`make ipk-bins\` can download and run both; one
marked "(assets pending)" is a release upstream has announced whose
binaries are still uploading.

Releases: https://github.com/$UPSTREAM_REPO/releases

This issue is maintained by \`.github/workflows/watch-upstream.yml\`: it is edited
in place for the next release and closed when both channels are current. It
never bumps, tags or publishes.
EOF
)"

if [ "$DRY_RUN" = true ]; then
	if [ -n "$EXISTING" ]; then
		echo "dry run: would update issue #$EXISTING to '$TITLE'"
	else
		echo "dry run: would open an issue titled '$TITLE'"
	fi
	echo "$BODY" | sed 's/^/  | /'
	exit 0
fi

if [ -n "$EXISTING" ]; then
	gh issue edit "$EXISTING" --repo "$TRACKER_REPO" --title "$TITLE" --body "$BODY"
	echo "updated issue #$EXISTING"
else
	gh issue create --repo "$TRACKER_REPO" --title "$TITLE" --body "$BODY"
fi
