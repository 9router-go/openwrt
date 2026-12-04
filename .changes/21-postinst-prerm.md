### postinst and prerm now covered by the shell harness

`scripts/openwrt-shell-harness.py` drove only the init body, the healthcheck,
`9router-go-backup` and `9router-go-feed`. The install-time runtime copy, the
version gate that decides when to replace it and the `sysupgrade.conf` append
were reached by nothing but the ~25-minute VM/kiri suites, so an idempotency
regression in either script shipped and was found on hardware.

Sixteen new cases drive the packaged text of both scripts with their absolute
paths retargeted into the harness temp dir: the first install writes the runtime
copy and records the version, a second install with the same version does not
rewrite it, a differing recorded version does, a non-default `data_dir` is
appended to `/etc/sysupgrade.conf` exactly once, `prerm upgrade` exits early and
leaves user state alone, a real `prerm` removes the cron entry and the LAN
firewall rule through the init script while keeping the database, and both
scripts exit early under `IPKG_INSTROOT`.