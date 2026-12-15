### The feed write replaces customfeeds.conf in place, never over a symlink

`9router-go-feed add`/`remove` built a `$CONF.tmp` and `mv -f`'d it over
`/etc/opkg/customfeeds.conf`. When the operator's conf is a symlink onto a
shared feed list, the mv replaced the link with a regular file: the target
kept only its old lines, the new path lost every line the target carried,
and the mount the link pointed at stopped receiving writes.

Both write sites now `cat` into the conf in place - the same pattern
postinst's `conf_write` uses on /etc/sysupgrade.conf - so the link, the
mode and the inode survive. A shell-harness case drives `add` and `remove`
against a symlinked conf and asserts the link stays a symlink with the
operator's feed line present.