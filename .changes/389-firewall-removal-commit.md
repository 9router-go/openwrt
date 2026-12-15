### Fixed

- The firewall removal paths now check the `uci commit` status instead of
  discarding it: `openwrt/9router-go.init`'s `firewall_disallow_lan` logs
  `cannot commit the firewall config: the LAN rule is not removed` and returns 1
  (propagated by `start_service`), and `openwrt/prerm` moves its success log
  inside the success branch. A read-only `/etc` or a full overlay no longer
  leaves a committed LAN rule that is reported as removed.
  `openwrt/9router-go.init`, `openwrt/prerm`,
  `scripts/openwrt-shell-harness.py`