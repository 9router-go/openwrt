### test(vm): the marker checks are satisfied by the console echo

Three QEMU-suite assertions read a marker the guest command itself prints,
while `Serial.command()` returns the console echo of the sent line and strips
only its own completion token, so `"DATADIR_OK" in out` (the fatal data-dir
check), `"LUCI_OK" in out` and `"DBKEPT" in out` were true for a failed tmpfs
mount, a missing LuCI controller and a removed database. Each now asserts the
command's exit status, the shape the `INSTALL_RC`, `NETCFG_RC` and `rc=`
checks already use, so a full rootfs, a broken LuCI tree or a deleted
database fails the suite instead of walking on into a degraded install.