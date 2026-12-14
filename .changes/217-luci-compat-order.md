### `luci-compat` is a prerequisite, installed before the app

The "LuCI variants" section offered `opkg install luci-compat` after the app
install, while the package ships `Depends: luci-base` on purpose (`luci-compat`
does not exist on 18.06) and the postinst hint fires after the fact. On a stock
21.02+ image a reader who followed the old text installed a page that never
appeared. `docs/OPENWRT.md` now shows the two install lines in order and names
why the dependency cannot be declared.