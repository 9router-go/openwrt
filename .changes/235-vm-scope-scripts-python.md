### Fixed

- The VM job's scope filter now matches `scripts/python` — the launcher both
  suites run through — and the two release helpers whose only coverage is
  their Go tests, so a PR touching any of them no longer skips the only job
  that exercises it. `.github/workflows/openwrt-vm-test.yml`