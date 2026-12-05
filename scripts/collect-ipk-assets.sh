#!/bin/sh
# collect-ipk-assets.sh — flatten the merged build artifact into the release's
# asset directory.
#
# The build workflow uploads one artifact per OpenWrt release
# (dist/ipk/<release>/<arch>/), and download-artifact merges them under a
# single directory, so the merged layout is two levels deep:
# <ipk-packages>/<release>/<arch>/. This script walks that layout, and it
# exists as a script rather than inline YAML because the bug it fixes was
# invisible: a step globbing one level up collected release directories, found
# no .ipk under them, and every `v*` tag push ended red at the last step with
# no release assets. A shell test can run this; it cannot run YAML.
#
# Usage: collect-ipk-assets.sh <ipk-packages-dir> <assets-dir>
#
# The package bytes do not depend on the OpenWrt release (one binary target per
# architecture, verified elsewhere), so the duplicate per-release copies
# collapse onto each other and the last release processed wins — the same
# collapse the workflow's own comment assumes.
#
# 18.06 floor: no `find`, no bashisms, no GNU options. An unmatched glob is a
# literal string, so every glob is guarded with `[ -e ]`.

set -eu

src=${1:?usage: collect-ipk-assets.sh <ipk-packages-dir> <assets-dir>}
dest=${2:?usage: collect-ipk-assets.sh <ipk-packages-dir> <assets-dir>}

[ -d "$src" ] || {
    echo "collect-ipk-assets: $src is not a directory" >&2
    exit 1
}

# The layout is fixed by ipkbuild: it writes <out>/<arch>/, and the workflow
# passes -out dist/ipk/<release>. Count before copying: a tree with the wrong
# depth is a build-layout change, and the failure has to say so rather than
# degenerate into cp's "missing destination file operand".
count=0
for ipk in "$src"/*/*/*.ipk; do
    [ -e "$ipk" ] && count=$((count + 1))
done
[ "$count" -ge 2 ] || {
    echo "collect-ipk-assets: no .ipk under $src/<release>/<arch>/ (found $count)" >&2
    exit 1
}

mkdir -p "$dest"
for dir in "$src"/*/*/; do
    [ -d "$dir" ] || continue
    arch=${dir%/}
    arch=${arch##*/}
    took=0
    for ipk in "$dir"*.ipk; do
        [ -e "$ipk" ] || continue
        cp "$ipk" "$dest"/
        took=$((took + 1))
    done
    [ "$took" -ge 1 ] || {
        echo "collect-ipk-assets: $dir holds no .ipk" >&2
        exit 1
    }
    # The feed index belongs to the architecture, and both releases build the
    # same one; the compressed form travels alongside because opkg asks for it.
    cp "$dir/Packages" "$dest/Packages.$arch"
    cp "$dir/Packages.gz" "$dest/Packages.$arch.gz"
done

# A release needs both packages for at least one architecture: the main package
# and the LuCI app. One .ipk alone is a half-collected asset set that cannot
# install the dashboard.
got=0
for ipk in "$dest"/*.ipk; do
    [ -e "$ipk" ] && got=$((got + 1))
done
[ "$got" -ge 2 ] || {
    echo "collect-ipk-assets: collected $got .ipk into $dest, expected at least 2" >&2
    exit 1
}
ls -l "$dest"