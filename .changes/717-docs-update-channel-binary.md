### docs(OPENWRT): spell the update-channel binary 9router-go (#717)

- the update-channel section told an operator that auto_update replaces /opt/9router/bin/9router.go — a file the package never installs; the runtime copy is 9router-go in the launcher and postinst, and the sentence now names it.