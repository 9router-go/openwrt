### Fixed

- The LuCI page's numeric fields now refuse the values their readers clamp
  away, through one shared `numeric_cap` helper carrying each reader's own
  bound and floor: `auto_update_interval_hours`, `backup_keep`, `mem_limit`,
  `nofile_limit`, `healthcheck_threshold` and `healthcheck_timeout` no
  longer show a saved number the runtime never uses.
  `openwrt/luci-app-9router-go/luasrc/model/cbi/9router-go/main.lua`