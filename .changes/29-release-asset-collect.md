## fix(release): the publish step cannot find a single `.ipk`, so every tag push ships none

The merged build artifact is two levels deep (`ipk-packages/<release>/<arch>/`),
and the "Collect the release assets" step globbed one level up — collecting
release directories that hold no `.ipk`, failing under `set -euo pipefail`,
and ending every `v*` tag push red with no release assets. `v1.9.17` and
`v1.9.18-exp.6` both ran this path.

`scripts/collect-ipk-assets.sh` walks the real depth, asserts it before
copying, and the workflow calls it. Go tests drive the script against both
layouts; RED proven by removing the script.