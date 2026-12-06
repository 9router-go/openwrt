## Fixed

- The VM suite's `/health` poll printed `WAITED=<n>` on every path and the check
  only looked for that token, so a guest where the package installed but the
  gateway never served its port passed the required job's central assertion. The
  loop now records whether the poll succeeded (`OK=0|1`) and the check asserts
  `OK=1`, keeping the wait in the output for the slow-boot case.
