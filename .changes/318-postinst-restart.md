### postinst restarts the service so an upgrade takes effect

- `openwrt/postinst` called `/etc/init.d/9router-go start` on every install; on the upgrade path prerm leaves the old process running and procd's `start` skips a running instance, so the pre-upgrade binary kept serving until a reboot. It now calls `restart` (stop before start), matching the init script's own promise that postinst restarts the service itself.
- The harness adds the case `postinst restarts the service instead of starting it`, which asserts the init-call log holds a `restart` and no bare `start`.
