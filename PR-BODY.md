## The gap

The gateway reads two more environment variables this package never exported:
`LOG_FILE` (its own log file) and `LOG_FORMAT` (`text` or `json`), next to the
`LOG_LEVEL` that PR #12 made work. On a router that matters twice over:

- procd already pipes the process's stdout into logd (`stdout 1`), so the
  gateway's log lands in `logread` — but there is no way to ask for the
  gateway's own file, which is what an operator with a logrotate habit, a
  `tail -f` workflow, or a shared mount actually wants.
- There is no way to switch the format to JSON for an operator shipping the
  file into a collector.

Both options are absent from `9router-go.config`, `docs/OPENWRT.md` and the
init script's option reads — the same class of gap #12 fixed for `log_level`.

## The change

- `9router-go.init`: read `log_file` and `log_format` beside the other options.
  `LOG_FILE` is exported only when non-empty (an empty file path is not the
  same contract as an unset one). `LOG_FORMAT` is passed through only when it
  names a format the gateway has (`text` or `json`), so a typo reads like an
  absent option instead of an unknown value the gateway has to reject.
- `9router-go.config`: both options with commented defaults, empty file and
  `text` format.
- `docs/OPENWRT.md`: the UCI block and a paragraph explaining why both are
  opt-in, why `/tmp` is the preferred `log_file` path (tmpfs; a path on flash
  is a wear decision), and the value set.

## Verification

Local gates on this branch:

- `go test ./...`, `gofmt -l .`, `go vet ./...` — clean.
- `scripts/python scripts/openwrt-shell-harness.py --src openwrt` — 54/54
  (49 pre-existing plus 5 new).
- Before/after: with only the init change stashed (script text at
  `origin/main`), the three positive cases fail — `log_file becomes LOG_FILE`,
  `log_format json becomes LOG_FORMAT`, `log_format text becomes LOG_FORMAT`
  (51/54). With the fix applied, all 54 pass.
- The "unknown log_format exports nothing" and "empty log_file exports
  nothing" cases pass either way, which is the point: they pin the guard.

## Notes

- No new `go.mod` require; no packaged-script behaviour beyond the two env
  exports.
- This touches only the start path; the VM suite is the gate that exercises a
  real boot. It was not run locally (273 MB image, ~25 minutes); the shell
  harness drives the same script text against stubs, the cheaper assertion this
  repo's Definition of Done names for a service-start change.
- Sole-owner note: `luqman-v1/9router-go` dropped its `openwrt/` tree in
  #1776, so there is no upstream script to mirror or upstream to.