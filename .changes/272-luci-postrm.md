### The LuCI app ships a postrm

Removing `luci-app-9router-go` left its menu entry cached: LuCI 19.07+ caches controller and menu discovery under `/tmp`, and only the postinst cleared those files. A `postrm` now ships the same two `rm -f` lines, run on removal.