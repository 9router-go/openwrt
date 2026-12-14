### Fixed

- `bump-version.sh` refuses a version that is not newer than the current
  `VERSION`, using the release-line/pre/expn rule the gateway-release
  workflow already uses, so a bump can no longer move the version (and the
  stable manifest) backwards.
- The stable manifest is computed and verified before `VERSION` is written
  last, so a failed manifest edit can no longer leave the tree on the new
  `VERSION` with the old manifest. `scripts/bump-version.sh`