### The kiri suite refuses a dist dir with no luci ipk, naming the missing package

- `luci_ipk` was built and never existence-checked, and the guard at the
  install site tested a variable that is never empty — so a partial dist dir
  holding only the gateway walked into `kiri cp` failures, then opkg install
  failures, and ended FAILED with no line naming the missing file or the make
  command. The package pick now mirrors the gateway guard: name the expected
  filename, the VERSION it names, the make command, and exit 1 before a
  container is built. The dead `[ -n "$luci_ipk" ]` guard is deleted.
- The harness adds the executed case: a gateway-only dist dir must print the
  naming line and exit 1.