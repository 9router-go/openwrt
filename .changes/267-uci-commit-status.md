### Fixed

- A failed `uci commit firewall` was swallowed and the firewall reload ran on the
  uncommitted config anyway: with a read-only `/etc` or a full overlay, the reload
  loaded the previous committed config while `start_service` exited 0 claiming the
  rule allows the port, and the rule vanished on the next boot with no trace. The
  commit status now decides the reload: on failure the allow path logs one line
  naming the port and `start_service` answers non-zero. Covered by new
  shell-harness cases (RED before: reload ran, start exited 0; GREEN after:
  429/429). The harness's stub `uci` gained a failable `commit` and the firewall
  reload rewrite became observable.
