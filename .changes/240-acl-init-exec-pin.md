### The ACL's init-script exec grant is pinned

The LuCI controller runs `/etc/init.d/9router-go` for the Start/Stop/Restart
buttons, but only the backup helper's exec grant was asserted — losing the
init-script line from `acl.json` failed no test while every service button
answered rpcd "Permission denied". `tools/ipkbuild/main_test.go` now asserts
both paths carry an `exec` grant.