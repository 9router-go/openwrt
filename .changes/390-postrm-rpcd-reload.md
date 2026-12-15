### Removing luci-app-9router-go reloads rpcd so the deleted ACL grant stops

- `postrm` cleared the two LuCI caches only. opkg deletes
  `/usr/share/rpcd/acl.d/luci-app-9router-go.json`, but rpcd reads its ACL
  set at load, so the exec grants for the init script and the backup helper
  stayed answerable until the next reboot or rpcd restart — a state the
  install path explicitly refuses to leave. The removal now carries the
  postinst's guarded `/etc/init.d/rpcd reload`, a no-op on 18.06 which has
  no rpcd, and the Go pin's postrm table gained the reload row.