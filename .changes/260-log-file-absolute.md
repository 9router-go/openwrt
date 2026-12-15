### Fixed

- `log_file` was exported whenever non-empty, with none of the guards the other
  options carry: the gateway opens it with `O_CREATE` relative to its cwd (`/` for a
  procd instance), so a value like `gateway.log` wrote `/gateway.log` — a flash write
  on a wear-sensitive device, gone on reboot, while the option claimed it was being
  written. `LOG_FILE` is now exported only for an absolute path; a relative value
  logs one refusal line and exports nothing. Covered by a new shell-harness case
  (RED before: no `LOG_FILE` guard; GREEN after: 428/428).
