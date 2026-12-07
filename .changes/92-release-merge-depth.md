## Fixed

- `release.yml` downloaded the per-release artifacts with `merge-multiple: true`,
  which extracts their contents flat into `ipk-packages/`. The collector walks
  `ipk-packages/<artifact>/<arch>/`, found 0 `.ipk`, and exited 1 — so the publish
  step never ran and no `v*` tag shipped a package. The flag is removed, so each
  artifact lands in its own directory at the depth the collector reads.
