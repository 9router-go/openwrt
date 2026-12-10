### test(vm): the opkg update and remove checks assert no verdict

The two lifecycle checks named for opkg actions asserted only that the string
`"Collected errors"` was absent from a window over the command's output, which
measures neither that opkg read the served feed nor that it removed the
package. Measured on the 18.06.9 and 23.05.5 images this CI boots: busybox
opkg's stdout block-buffers behind stderr when piped, so
`opkg update 2>&1 | tail -5` ended on the stock telephony lines while the
guest's own `opkg update` exited 1 and left no `9router-go` list in
`/var/opkg-lists/` — the update check passed an update that failed. And
`opkg remove` of a package that is not installed answers
`No packages removed.` with rc=0, which the old condition accepted as a
removal. The update now runs observed — the guest's exit status plus opkg's
own `Downloading`/`/var/opkg-lists/9router-go` lines for the served index,
recorded rather than asserted because an unsigned feed's drop is what opkg
does by design — and the remove asserts the `Removing package 9router-go`
success line busybox prints on both releases.