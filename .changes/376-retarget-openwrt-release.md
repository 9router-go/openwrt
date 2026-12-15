### The feed architecture is a fixture of the case, not of the host

`detect_arch` reads `/etc/openwrt_release` first, and `retarget()` left that path
host-dependent: absent on a Debian-family runner, so the branch was dead code and
every arch assertion measured the `opkg` stub. The path is now a temp file, so a
case can write `DISTRIB_ARCH='mvebu'` and see `/mvebu` registered — and with the
file absent the opkg fallback still answers.
