### Fixed

- The LuCI page now enforces the bounds its own comments claimed:
  `max_json_body_mb` carries `numeric_cap(1024)` (0 still valid — the packaged
  default, the gateway's own ceiling), and `base_url` carries an origin validate
  mirroring the init script's export rule — `http://` or `https://` plus a host
  of letters, digits, `.`, `-` and `:` and nothing else, which is what refuses a
  path, a trailing slash, whitespace and every non-http(s) scheme. A value the
  export would drop is now refused on the page instead of being stored and shown
  as saved.
  `openwrt/luci-app-9router-go/luasrc/model/cbi/9router-go/main.lua`,
  `scripts/openwrt-shell-harness.py`