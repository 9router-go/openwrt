### Fixed

- Every `opkg upgrade` re-enabled a deliberately disabled service: postinst called
  `enable` unconditionally and prerm exits early on the upgrade argument, so an
  operator who ran `disable` had the rc.d links recreated by every upgrade and the
  service came back at the next boot. `enable` is now skipped when opkg passes the
  previous version as the second argument; a fresh install is still registered.
  Covered by a new shell-harness case: RED before (`configure 1.9.13` still called
  `enable`), GREEN after (437/437).
