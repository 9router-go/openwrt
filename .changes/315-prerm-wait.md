### Fixed

- `prerm` deleted the runtime copy without waiting for the process to die: the
  init-script stop is asynchronous, and when opkg has already removed the init
  script both calls fail silently, so the `rm` ran against an inode a live
  process was still exec-ing — an orphan holding the port with the package gone.
  prerm now captures the pid before the stop and polls for the process to
  disappear (bounded, one second apart) before unlinking the artifacts. Covered by
  a new shell-harness case: RED before (the copy was gone in 0.1s with the process
  alive), GREEN after (435/435); a prerm with no pid file still finishes at once.
