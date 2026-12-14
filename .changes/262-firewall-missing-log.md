### Fixed

- With no `/etc/config/firewall` (an image with no firewall package, or a config
  deleted by hand) both firewall functions returned 0 silently: `open_lan=1`
  reported a successful start with LAN access still closed and `open_lan=0` reported
  success with nothing removed, with no logger line on either path. Each
  missing-config early return now logs one line naming the config (and the port on
  the allow path). Covered by a new shell-harness case: RED before (only the
  `started on port` line appeared), GREEN after (430/430), start exits 0 both ways.
