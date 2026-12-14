### Fixed

- `start_service` returned 0 at the `enabled` gate before the firewall reconcile, so
  a service disabled with `option enabled 0` still committed the
  `9router-go-allow-lan` ACCEPT rule. The rule survived every boot with nothing
  listening on the port, and only `prerm` or an explicit `open_lan=0` start removed
  it. The disabled branch now calls `firewall_disallow_lan` before returning, so the
  rule follows the option in both directions, as docs/OPENWRT.md promises. Covered by
  a new shell-harness case (RED before: the disabled start left the rule committed).