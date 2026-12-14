### Fixed

- A runtime copy that cannot exec was left in place whenever the version record
  already matched: the replace gate is `[ ! -x $runtime ]` or a version difference,
  and `-x` checks a permission bit, so a truncated or wrong-architecture copy
  survived an upgrade while the launcher preferred it unconditionally — postinst
  reported installed and procd respawned a broken binary forever. The gate now
  probes the copy with `version` and replaces it when that fails, whatever the
  record says. Covered by a new shell-harness case (RED before: the unrunnable copy
  stayed in place with a matching record; GREEN after: 436/436); the harness's
  package-binary stub is runnable so the up-to-date case stays provable.
