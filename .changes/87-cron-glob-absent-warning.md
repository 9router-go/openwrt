## Fixed

- The cron-absent warning tested a glob inside `[ -e /etc/rc.d/*cron* ]`, so a
  box whose cron carries two rc.d links (the `S` start link and the `K` stop
  link) made busybox `[` reject the expanded extra word and the warning fire on
  a box whose cron works. The check now expands the glob once with `set --` and
  tests the first match, so a false "no cron is running" no longer trains the
  operator to ignore a real one.