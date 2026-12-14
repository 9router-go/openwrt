### Fixed

- A single failed grep in `conf_write` destroyed the operator's entire keep list:
  grep exits 2 on a read error or a bad pattern, and the `|| : > tmp` branch then
  handed an empty file to the `cat` that replaces `/etc/sysupgrade.conf`, so one
  failed grep wiped the keep set while the function returned 0 and the install
  printed success. A status above 1 now deletes the tmp, logs the failure and
  returns 1 without touching the operator's file. Covered by a new shell-harness
  case driving the shipped function against a write-only sysupgrade.conf: RED
  before (the whole list gone, no log, exit 0), GREEN after (436/436).
