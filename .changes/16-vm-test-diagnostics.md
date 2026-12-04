### A failed OpenWrt VM run is diagnosable from the run page

A red VM job ended at the suite's own `[FAIL]` line plus the last 4000 serial
characters — rarely where the guest broke — and QEMU's stderr never reached the
log at all, so explaining a red run meant re-running a 25-minute boot locally.

- The boot step tees each image's suite output to `vm-test-<release>.log`, and
  `openwrt-vm-test.py` already keeps QEMU's stderr under `/tmp/vm-9router-go/`;
  a failure-only `upload-artifact` step now attaches both as
  `vm-test-diagnostics` on the run's Artifacts section.
- The upload warns rather than errors on a missing file, so a job that failed
  before the VM boot still fails for its real reason, and a skipped job stays
  green.