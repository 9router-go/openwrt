# 9router-go on OpenWrt

Minimum supported release: **OpenWrt 18.06**. Everything in the package (procd
service, busybox shell, Lua LuCI) is written to that baseline; later releases
run the same files unchanged, and the architecture list covers the names 18.06
itself reports.

| Package | Contents | Architecture |
| --- | --- | --- |
| `9router-go` | the binary, the procd service, the UCI config, the helper scripts | per target, see below |
| `luci-app-9router-go` | the LuCI page (status, backup, start/stop/restart, settings) | `all` |

## Architectures

`opkg` installs a package only when its `Architecture` field matches the
device's `DISTRIB_ARCH` exactly, so one package is published per name. Only the
64-bit names below are built, from the three release-asset shapes the Makefile's
asset guard accepts (`linux-amd64`, `linux-arm64`, `linux-amd64-noavx`);
`linux-amd64-noavx` (for x86-64 CPUs without AVX) is not selected by default.
Every name in this table is served by one of those three.

| OpenWrt architecture | Typical devices |
| --- | --- |
| `x86_64` | x86/64, PC-based routers, VMs |
| `aarch64_generic` | armvirt/64, generic arm64 images |
| `aarch64_cortex-a53` | mediatek/mt7622, bcm2710, mvebu/cortexa53 |
| `aarch64_cortex-a72` | bcm27xx/bcm2711, mvebu/cortexa72 |

**32-bit ARM is not packaged by this repository**: `arm_cortex-a7_neon-vfpv4`,
`arm_cortex-a9_vfpv3`, `arm_cortex-a9_vfpv3-d16` and
`arm_cortex-a15_neon-vfpv4` each need a 32-bit ARM binary, and upstream
publishes no `linux-arm` **binary asset** for `make ipk-bins` to download.
Packing `linux-arm64` under those names is what this tree used to do — `opkg`
accepted it, because only `Architecture` is compared, and the router then failed
at exec with `Exec format error`; `tools/ipkbuild` now reads the ELF header and
refuses the pair.

Those devices are not without a package. Upstream's own release page carries
native 32-bit `.ipk` files built by upstream's packaging (not from a published
binary asset), for example
`9router-go_<version>_arm_cortex-a9_vfpv3.ipk`; fetch it from
<https://github.com/luqman-v1/9router-go/releases> and install the file with
`opkg install`. It is a separate build from this repository's packages, with the
same service layout.

**32-bit x86 (`i386_pentium4`) is likewise not packaged here**: there is no
`linux-386` binary asset. Upstream's release carries
`9router-go_<version>_i386_pentium4.ipk` for those devices.

**32-bit MIPS is not supported** (ramips `mipsel_24kc`, ath79/ar71xx
`mips_24kc`, lantiq). The blocker is the database driver, not this packaging:
`modernc.org/sqlite` is pure Go and ships no mips/mipsle port, so the gateway
cannot be built for those targets without cgo and a per-target C cross-compiler.
On such a router the gateway has no install path at all, package or otherwise.

Check the device's architecture before installing:

```sh
. /etc/openwrt_release && echo "$DISTRIB_ARCH"
```

## Install

No public feed is published (the GitHub Pages feed it used to be is gone). The
supported path is the release page:
<https://github.com/9router-go/openwrt/releases>, which carries
`9router-go_<version>_<arch>.ipk` and `luci-app-9router-go_<version>_all.ipk`
for every architecture in the matrix above.

```sh
# 1. Download the package for this device's architecture
. /etc/openwrt_release && echo "$DISTRIB_ARCH"

# 2. Install (use the file the previous step printed)
opkg install ./9router-go_<version>_<arch>.ipk
opkg install ./luci-app-9router-go_<version>_all.ipk   # optional, the router UI
```

`9router-go-feed` manages a feed registration for operators who serve their own
index; it never points at one for you. Passing a URL is what registers it, and
the architecture is appended:

```sh
9router-go-feed add http://<host>/<feed-root>   # writes /etc/opkg/customfeeds.conf
9router-go-feed status       # show what is registered
9router-go-feed remove       # drop it
```

The base must start with `http://` or `https://`. opkg fetches the `src/gz`
URL itself, so a base with no scheme (`github.com/x/y`) or a different scheme
(`ftp://`) is refused before the line is written, instead of failing the
operator's next `opkg update` with an error that names neither the bad line
nor the expected form. A base carrying whitespace, a `#` or a backslash is
refused the same way: opkg reads those as a truncated URL, a comment, or an
injected second feed line, and says nothing about it. The scheme is matched
case-insensitively — URLs are
usually pasted out of a browser, so `HTTPS://<host>/<feed-root>` registers
the same feed — and the error names the expected form with an example. A
trailing slash is stripped before the scheme is checked, because the
architecture is appended with one: `http://<host>/feed-root/` registers
`http://<host>/feed-root/x86_64`, not a doubled slash that 404s.

An `https` feed needs a TLS provider plus a CA bundle to fetch:
`libustream-*` and `ca-bundle`. Both are present on any image with
LuCI, and a minimal image can lack them — `opkg update` then fails with `SSL
support not available`, which names neither. `9router-go-feed add` checks
before it registers an `https` feed and prints the exact `opkg install` line
when something is missing; the feed line is still written, because the
provider has to be installable before the feed can be used. An `http` feed
(the form the test suites use, and the usual form for a LAN mirror) needs
neither.

The postinst restarts the service — an `opkg upgrade` leaves the old process
running and procd's `start` skips it — and prints the dashboard URL. Open
`http://<router-lan-ip>:20130`.

## Layout on the router

```
/usr/libexec/9router-go/9router-go       package binary (squashfs, read-only)
/usr/bin/9router-go                      launcher: execs the runtime copy when present
/etc/init.d/9router-go                   procd service
/etc/config/9router-go                   UCI config (conffile, survives upgrade)
/opt/9router/db/data.sqlite              database
/opt/9router/bin/9router-go              runtime copy (overlay, writable)
/opt/9router/bin/cloudflared             downloaded on first tunnel enable
/etc/9router-go/runtime-version          version of the runtime copy
/etc/9router-go/backup/                  database backups
/var/run/9router-go.pid                  pid file, written by the launcher
```

`/etc/9router-go/backup/` is flash-resident: one scheduled copy is a few
hundred kilobytes, scheduled runs prune to the newest `backup_keep` copies, and
the manual `save <file>` target is never pruned.

The split between the package binary and the runtime copy is deliberate. On
squashfs the package file cannot be rewritten, so a self-update would either
fail or corrupt the image. The launcher prefers `/opt/9router/bin/9router-go`,
which is writable, and postinst installs it.

`/opt` keeps its contents across a sysupgrade that keeps settings, but only
because this package ships `/lib/upgrade/keep.d/9router-go` naming
`/opt/9router/db` and `/opt/9router/uploads`. Without that drop-in OpenWrt's
default keep set (`/lib/upgrade/keep.d/base-files-essential` plus a
commented-out `/etc/sysupgrade.conf`) names nothing this package owns, and the
database would be discarded on every flash. The same file names
`/etc/9router-go/runtime-version` and `/etc/9router-go/sysupgrade-data-dir`,
the two small files the package needs back. `/etc/9router-go` itself is not
listed: sysupgrade stages its keep list in `/tmp`, which is RAM, and the
directory also holds `backup/`, which `9router-go-backup` fills with up to
`backup_keep` (7 by default) timestamped database copies plus the manual save
— the largest thing the package writes on flash, and a scheduled copy is
reproducible with `9router-go-backup save`. The drop-in is static, so a custom
`data_dir` outside `/opt/9router` is instead appended to
`/etc/sysupgrade.conf`; when that file is absent on a minimal image, postinst
warns with the two lines to add, because without them nothing keeps the
custom directory. The pair this package added is recorded in
`/etc/9router-go/sysupgrade-data-dir` — the `data_dir` it came from, and the
`db_path` when the database was moved with one — and the next install
reconciles it: move `data_dir` to another path and the old pair is removed,
move `db_path` and its keep directory is replaced, move either back to the
default and both the pair and the record go away. Hand-written lines in
`/etc/sysupgrade.conf` are never touched. `/tmp` and `/var` are still not preserved, which is why the
database is not there.

The pid file is written by the launcher before it exec's the binary, not by
`procd_set_param pidfile`: that parameter does not exist in every procd release
18.06 and later ship, and an unknown parameter makes procd.sh warn on every
boot.

## Configuration

UCI, `/etc/config/9router-go`:

```sh
uci set 9router-go.main.port='20130'      # dashboard is served here too
# a non-numeric or out-of-range port falls back to 20130 with a logd line:
# procd's respawn turns an unbindable port into a restart loop nobody reads
uci set 9router-go.main.host=''           # empty = all interfaces: the listener is
# reachable wherever the lan zone accepts input (OpenWrt's default);
# 127.0.0.1 = LAN-off. This is the switch, not open_lan
# a host that cannot bind (a URL, a path, whitespace, any byte outside the
# address/hostname set — a pasted 'user@192.168.1.1', a stray ';', a glob
# 'host*' —, a host:port pair, or a colon-spelled value that is not an
# address at all — a MAC's spelling 'aa:bb:cc:dd:ee:ff', a truncated
# 'fe80:12:34') falls back to all interfaces
# the same way, and the health check probes loopback for it
# A wildcard bind is not an address: '' (empty), '0.0.0.0' and '::' all listen
# on every interface, and the health check probes loopback for all three, the
# one address a wildcard bind always serves. An IPv6 literal is a bind address
# and passes through untouched, and the health probe reaches it as
# http://[<host>]:<port>/health. An IPv6
# literal written with its low 32 bits as a dotted quad ('::ffff:192.168.1.1',
# '2001:db8::192.168.1.1') is a bind address too — the runtime parses both.
# The mapped one, whose last 32 bits are the dotted quad
# ('::ffff:192.168.1.1'), listens on the IPv4 address itself, so the probe
# reaches that one as plain IPv4, http://192.168.1.1:<port>/health. A quad that
# is not the mapped form's low 32 bits ('2001:db8::192.168.1.1',
# '::ffff:0:192.168.1.1') is an IPv6 address all the way through and is probed
# bracketed, http://[2001:db8::192.168.1.1]:<port>/health. The mapped address
# written all in hex ('::ffff:c0a8:101' for 192.168.1.1) binds the same
# address and is probed as the ordinary IPv6 literal it is,
# http://[::ffff:c0a8:101]:<port>/health
# An IPv4 address is read only when it is a canonical dotted quad: four
# fields, each 0-255 with no leading zero. A digits-and-dots spelling the
# runtime refuses — an octet with a leading zero ('192.168.001.1'), one
# above 255 ('192.168.1.999'), a quad that is not four fields
# ('1.2.3.4.5', '192.168.1.') — falls back to all interfaces the same way,
# and the health check probes loopback for it
# The LuCI page accepts the same spellings and refuses the same ones with an
# error beside the field, so a Listen address the service would drop is never
# stored while the page keeps showing it.
# An underscore hostname ('my_router') is a legal DNS label the runtime
# resolves, and it is still refused here: the service logs the refusal
# distinctly (host 'my_router' is refused by the charset test, using ''
# (all interfaces)), the probe logs the same line naming its loopback
# fallback, and the page shows a refusal that names the charset test — so a
# refused legal hostname is never mistaken for a value no parser would read,
# and the every-interface fallback is visible rather than silent.
uci set 9router-go.main.data_dir='/opt/9router'
# the database can also be moved on its own: DB_PATH names the file, and postinst keeps the directory holding it (see Database on a USB mount)
uci set 9router-go.main.db_path=''
uci set 9router-go.main.auto_update='0'
uci set 9router-go.main.log_level='info'    # only debug/info/warn/error are exported; anything else exports nothing (logread names the refusal)
uci set 9router-go.main.log_format='text'   # only text/json are exported; anything else keeps the gateway's own default
uci set 9router-go.main.log_file=''         # empty = stdout, which procd pipes into logd
# only a whole number 1..1024 is exported; 0 (default) and any other value export nothing (see JSON body limit)
uci set 9router-go.main.max_json_body_mb='0'
# only a non-empty http(s) origin is exported; a value carrying whitespace, a path or any other byte exports nothing (see External origin)
uci set 9router-go.main.base_url=''
# the loopback URLs the gateway exports into CLI-tool configs; only a
# non-empty http(s) URL (host charset, 256-byte bound) is exported, empty
# (default) exports nothing (see Loopback URL for CLI tools)
uci set 9router-go.main.anthropic_base_url=''
uci set 9router-go.main.ninerouter_url=''
uci set 9router-go.main.initial_password='…'  # first dashboard login, empty = none
# the operator's own client key: 32..256 characters of letters, digits, '_' and '-' export 9ROUTER_API_KEY; anything else exports nothing (see Reserved API key)
uci set 9router-go.main.reserved_api_key=''
# the three web stealth executors' plain-HTTP switches, all default 0: 1
# exports GEMINI_WEB_PLAIN_HTTP / DEEPSEEK_WEB_PLAIN_HTTP /
# GROK_WEB_PLAIN_HTTP=1 (see Web stealth executors)
uci set 9router-go.main.gemini_web_plain_http='0'
uci set 9router-go.main.deepseek_web_plain_http='0'
uci set 9router-go.main.grok_web_plain_http='0'
# the opencode executor's two stealth switches, both default 0: 1 exports
# OPENCODE_PLAIN_HTTP / OPENCODE_V2_REFERENCE_FINGERPRINT=1 (see Web stealth executors)
uci set 9router-go.main.opencode_plain_http='0'
uci set 9router-go.main.opencode_v2_reference_fingerprint='0'
# only an http(s) URL up to 512 bytes is exported; empty (default) keeps GitHub in place (see GitHub mirrors)
uci set 9router-go.main.github_api_mirror=''
uci set 9router-go.main.github_raw_mirror=''
# the three Azure OpenAI settings, all default empty: an http(s) URL exports
# AZURE_ENDPOINT, and a value up to 64 characters exports AZURE_API_VERSION /
# AZURE_DEPLOYMENT; empty or a refused value exports nothing and the gateway
# keeps its own defaults (see Azure OpenAI)
uci set 9router-go.main.azure_endpoint=''
uci set 9router-go.main.azure_api_version=''
uci set 9router-go.main.azure_deployment=''
# the seven Zcode client-identity overrides, all default empty: one line of
# letters, digits, '.', ':', '/', '_' and '-' up to 128 bytes exports the
# matching ZCODE_* variable (256 bytes for the seed, which keys the HMAC every
# session id is derived from); empty or a refused value exports nothing and
# the gateway keeps its own defaults (see Zcode client identity)
uci set 9router-go.main.zcode_identity_app_version=''
uci set 9router-go.main.zcode_identity_platform=''
uci set 9router-go.main.zcode_identity_release_channel=''
uci set 9router-go.main.zcode_identity_language=''
uci set 9router-go.main.zcode_identity_timezone=''
uci set 9router-go.main.zcode_identity_os_version=''
uci set 9router-go.main.zcode_identity_session_seed=''
# only an http(s) or socks5 URL up to 512 bytes is exported, as all three of
# HTTP_PROXY / HTTPS_PROXY / ALL_PROXY, and the bypass list as NO_PROXY; empty
# (default) exports nothing and the gateway dials providers directly (see Upstream proxy)
uci set 9router-go.main.upstream_proxy=''
uci set 9router-go.main.upstream_no_proxy=''
# only 1 exports JAILBREAK_IMPORT_ALLOW_PRIVATE=1; 0 (default) and any other value export nothing (see Jailbreak import)
uci set 9router-go.main.jailbreak_import_allow_private='0'

# only auto/always/off is exported; empty (default) keeps the executor's own
# auto, and any other spelling exports nothing (see Kiro)
uci set 9router-go.main.kiro_create_response=''
# only the executor's own off words (off/0/false/no/disabled) are exported;
# empty (default) keeps the integrity gate on (see Kiro)
uci set 9router-go.main.kiro_integrity_gate=''
# the two GitHub Copilot profile overrides, both default empty: a version
# token (leading letter or digit, then letters, digits, '.', '_' or '-', up
# to 32 characters) exports GITHUB_COPILOT_CLI_VERSION and a UUID exports
# GITHUB_COPILOT_MACHINE_ID; empty or a refused value exports nothing and
# the gateway keeps its own version and mints its own device id (see GitHub
# Copilot profile)
uci set 9router-go.main.github_copilot_cli_version=''
uci set 9router-go.main.github_copilot_machine_id=''
# the two agy paths, both default empty: only an absolute path is exported
# as AGY_PATH / AGY_ACP_DATA_DIR; the flag defaults on and only '0' exports
# AGY_ACP_POOL=false, which disables the pool (see Antigravity Code)
uci set 9router-go.main.agy_path=''
uci set 9router-go.main.agy_acp_data_dir=''
uci set 9router-go.main.agy_acp_pool='1'
# the seven OAuth app override pairs, all default empty: a set client id or
# secret up to 256 bytes exports <PROVIDER>_OAUTH_CLIENT_ID /
# <PROVIDER>_OAUTH_CLIENT_SECRET; empty exports nothing and the gateway keeps
# the app it ships with (see OAuth app overrides)
uci set 9router-go.main.codex_oauth_client_id=''
uci set 9router-go.main.codex_oauth_client_secret=''
uci set 9router-go.main.github_oauth_client_id=''
uci set 9router-go.main.github_oauth_client_secret=''
uci set 9router-go.main.gemini_cli_oauth_client_id=''
uci set 9router-go.main.gemini_cli_oauth_client_secret=''
uci set 9router-go.main.xai_oauth_client_id=''
uci set 9router-go.main.xai_oauth_client_secret=''
uci set 9router-go.main.qoder_oauth_client_id=''
uci set 9router-go.main.qoder_oauth_client_secret=''
uci set 9router-go.main.qoder_cn_oauth_client_id=''
uci set 9router-go.main.qoder_cn_oauth_client_secret=''
uci set 9router-go.main.qoder_team_oauth_client_id=''
uci set 9router-go.main.qoder_team_oauth_client_secret=''
# only 1 exports NO_INSTALL_CA=1; 0 (default) and any other value export nothing (see MITM root CA)
uci set 9router-go.main.no_install_ca='0'
# the gateway's prompt-injection guard, the one option that ships on: 0
# (not the default) exports INJECTION_GUARD_DISABLED and stops the screening
# (see Prompt injection guard)
uci set 9router-go.main.injection_guard='1'
# the six CodeBuddy (CN/INTL) and Cline OAuth app overrides, all default empty:
# each id/secret pair exports only when set, up to 256 bytes, naming its
# provider's token exchange (see CodeBuddy and Cline OAuth apps)
uci set 9router-go.main.codebuddy_cn_oauth_client_id=''
uci set 9router-go.main.codebuddy_cn_oauth_client_secret=''
uci set 9router-go.main.codebuddy_intl_oauth_client_id=''
uci set 9router-go.main.codebuddy_intl_oauth_client_secret=''
uci set 9router-go.main.cline_oauth_client_id=''
uci set 9router-go.main.cline_oauth_client_secret=''
# the two ZCode plan settings, both default empty: only an http(s) origin is
# exported as ZCODE_OAUTH_ORIGIN and a value up to 256 bytes as
# ZCODE_PLAN_JWT; empty or a refused value exports nothing and the gateway
# keeps its own origin and dashboard connections (see ZCode plan)
uci set 9router-go.main.zcode_oauth_origin=''
uci set 9router-go.main.zcode_plan_jwt=''
# the retired master key, exported as ROUTER_MASTER_KEY_PREVIOUS: only a
# base64 32-byte key (44 characters of the base64 alphabet plus one trailing
# '=' pad) is exported; empty (default) and every refused value export
# nothing (see Router master key)
uci set 9router-go.main.router_master_key_previous=''
# the extra CA bundle, default empty: an absolute path under the configured
# data_dir or /etc exports NODE_EXTRA_CA_CERTS and the gateway loads the
# bundle beside the system roots; empty or a refused value exports nothing
# (see Extra CA bundle)
uci set 9router-go.main.extra_ca_certs=''
# the MiniMax Code response-header wait in milliseconds; 0 (default) keeps
# the gateway's own bound, a positive whole number is exported as
# MINIMAX_CODE_RESPONSE_HEADERS_TIMEOUT_MS (see MiniMax Code timeouts)
uci set 9router-go.main.minimax_headers_timeout_ms='0'
# filled once by postinst with the base64 of 32 random bytes; only that shape is exported, anything else is refused (see Router master key)
uci set 9router-go.main.router_master_key=''
# the GitHub token: one word of the token alphabet up to 256 bytes exports
# GITHUB_TOKEN and raises the api.github.com quota; empty (default) exports
# nothing and keeps the anonymous quota (see GitHub token)
uci set 9router-go.main.github_token=''
# only an absolute path up to 256 bytes is exported; empty (default) exports
# nothing and the gateway keeps its own defaults (see Desktop app paths)
uci set 9router-go.main.minimax_desktop_data_dir=''
uci set 9router-go.main.autoclaw_snapshot=''

# the force-fallback switch, default '0': 1 exports
# FORCE_FALLBACK_ON_ALL_UNAVAILABLE=true and '0' exports
# FORCE_FALLBACK_ON_ALL_UNAVAILABLE=false, the same behaviour the gateway
# gives an unset variable (see Force fallback)
uci set 9router-go.main.force_fallback='0'

# the pprof switch, default '0': '1' exports PPROF_ENABLED=true and
# registers /debug/pprof; '0' exports nothing and the endpoint stays
# unregistered (see Profiling)
uci set 9router-go.main.pprof='0'
# the Qoder model-queue wait in milliseconds; 0 (default) keeps the
# gateway's own bound, a positive whole number is exported as
# QODER_MODEL_QUEUE_MAX_WAIT_MS (see Qoder model queue wait)
uci set 9router-go.main.qoder_model_queue_max_wait_ms='0'
# the seat retry budget in milliseconds; a positive value up to 600000 is
# exported as SEAT_ATTEMPT_BUDGET_MS, 0 (default) keeps the gateway's own
# budget (see Seat attempt budget)
uci set 9router-go.main.seat_attempt_budget_ms='0'
# the update channel's three settings, all default empty: an http(s) URL up to
# 512 bytes exports UPDATE_URL / UPSTREAM_API_BASE, and an 'owner/repo' slug of
# up to 128 characters exports UPDATE_REPO; empty (the default) exports nothing
# and the gateway keeps its own channel, and with auto_update='0' (the
# default) opkg owns the version and these change nothing the package install
# (see Update channel)
uci set 9router-go.main.update_repo=''
uci set 9router-go.main.update_url=''
uci set 9router-go.main.upstream_api_base=''
# the two project onboarding retries, both default 0 (the gateway's own
# numbers): a whole number exports ONBOARD_MAX_ATTEMPTS (up to four digits)
# or ONBOARD_RETRY_DELAY_MS (up to seven); anything else exports nothing (see
# Project onboarding)
uci set 9router-go.main.onboard_max_attempts='0'
uci set 9router-go.main.onboard_retry_delay_ms='0'
uci commit 9router-go
/etc/init.d/9router-go restart
```

The log options are opt-in on purpose. The default keeps the process's stdout,
which procd pipes into logd, so `logread` sees the gateway with no extra file
anywhere. `log_file` is for operators who want the gateway's own file
(`tail -f`, logrotate habits, a shared mount); prefer `/tmp` — it is tmpfs, and
a path on flash is a wear decision the operator should make knowingly. It must
also be an absolute path: the init script refuses a value that does not begin
with `/`, logs the refusal, and leaves the gateway on stdout only, so a
relative name never produces a file.
`log_format` is `text` (what logd and the LuCI log view read) or `json` (for
shipping the file into a collector). The init script exports `LOG_FORMAT` only
for those two values; any other value exports nothing, so a typo reads like an
absent option and the gateway keeps its own default instead of being handed a
format it does not have.

The same settings appear in LuCI under **Services → 9router-go**, plus a status
badge, a dashboard link that uses the router's own hostname, and
Start/Stop/Restart buttons. Those buttons call `/etc/init.d/9router-go` through
a small LuCI endpoint, so they still work when the gateway's own HTTP listener
is wedged. **Backup now** lives on the same row: it runs
`/usr/bin/9router-go-backup save` (the same command as below) through that
endpoint and prints the saved path — or the failure message — next to the
status badge, so a device never opened from a shell still gets a backup.

### LuCI variants

The package ships the **Lua** LuCI tree (`luasrc/`), because that is what 18.06
and 19.07 run natively. On 21.02 and later, LuCI is JS-only and the Lua runtime
lives in a separate package, so `luci-compat` is a prerequisite and is installed
**before** the app:

```sh
opkg install luci-compat     # 21.02+ only, install before the app
opkg install ./luci-app-9router-go_<version>_all.ipk
```

The package cannot declare the dependency itself: it ships `Depends:
luci-base` on purpose, because `luci-compat` does not exist on 18.06 and
depending on it would make the app uninstallable on the oldest release this
repository supports. On a stock 21.02+ image a reader who skips it installs a
page that never appears — installing the app prints a hint naming the missing
package.

The gateway itself does not depend on LuCI; the page is optional.

## Dashboard password
The gateway ships no password of its own. With `initial_password` empty, the
gateway keeps its built-in default password and refuses every remote login: a
login over the LAN is answered with "Default password must be changed" until
the password is changed from the router's own loopback. Setting
`initial_password` provides the first password instead — the value is exported
as `INITIAL_PASSWORD` at every start, not only the first one, so changing it in
the config and restarting is enough.

That guard is correct — a router sold with a known dashboard password is a
router anyone on the LAN can reconfigure — but it leaves an operator who only
has the web UI stuck until they have a shell. Setting the password at install
time skips it:
```sh
uci set 9router-go.main.initial_password='a-password-you-choose'
uci commit 9router-go
/etc/init.d/9router-go restart
```
The value is exported as `INITIAL_PASSWORD` and is **plain text in
`/etc/config/9router-go`** (mode `0644`, like every UCI file). Change it from
the dashboard after the first login, which stores a bcrypt hash in the settings
database, and then clear the option so the plain-text copy goes away:
```sh
uci set 9router-go.main.initial_password=''
uci commit 9router-go
```
Note that this file already holds `jwt_secret`, which is enough to forge a
session, so a local reader has an equivalent secret either way; the option does
not widen the exposure, it just makes the file worth protecting. It is
world-readable by default, so do not reuse a password from anywhere else.

`jwt_secret` signs every dashboard session. postinst fills it once from
`/dev/urandom` at install time, and the LuCI page now carries a masked field for
it: replacing it signs out every open session, which is the point — an operator
who believes the secret leaked no longer needs a shell to replace it. The field
is a password input, so an untouched Save submits empty and the page keeps the
stored secret: replacing it means typing a new value, and the only way to blank
it deliberately is the dashboard's own rotation or a `uci delete` on the CLI.
`trusted_proxies` and `backup_time` are deliberately the other way round — an
empty submission deletes the stored option — because what they hold is an
operator-managed setting the runtime can read as absent (no trusted range, or
its own 03:30), not a credential generated once at install.
The same goes for every other UCI option: the LuCI page is the shell-free
surface, and the ipkbuild test suite fails when a config option has no field on
it.

`api_key_secret` and `machine_id_salt` are the other two secrets the gateway
reads from the environment, both with a hardcoded fallback. postinst fills each
one once from `/dev/urandom` exactly like `jwt_secret`, so a fresh install no
longer runs the published default of either — an API key and a machine id that
are the ones printed in the repository. The init script exports each only when
the option is set, and rotating either is a `uci set` on the option: leave it
empty and the gateway uses its own default again.

## Reserved API key

```sh
uci set 9router-go.main.reserved_api_key='sk-your-own-key'
uci commit 9router-go
/etc/init.d/9router-go restart
```

The gateway reserves `9ROUTER_API_KEY` for the operator's own client key
(`internal/db/apikeys_import.go`): the key import refuses to overwrite the row
holding the same secret, because that key is never a database row — importing
it would create a second credential the operator cannot see or revoke. The
option is exported as that variable only when it is set: empty (the default)
leaves it unset and every import is accepted.

The accepted shape is the importer's own — 32..256 characters of letters,
digits, `_` and `-`, with no whitespace. A value outside it exports nothing
and leaves a line in `logread -e 9router-go` naming the refusal, because a
key the importer would never store can never equal a stored key: exported
anyway it would be a setting that looks enabled and matches nothing. The
value is plain text in `/etc/config/9router-go` like every other option, so
rotate it from the dashboard and clear the option afterwards the way
`initial_password` is cleared.

## Router master key

```sh
uci set 9router-go.main.router_master_key_previous='<the retired base64 32-byte key>'
uci commit 9router-go
/etc/init.d/9router-go restart
```

The gateway's vault reads `ROUTER_MASTER_KEY_PREVIOUS` as a base64 32-byte
key (`internal/vault/vault.go`): the retired key stays accepted, so a DEK
wrapped under the old master key still opens. That is the whole revert path
for a rotation — move the new key back into `ROUTER_MASTER_KEY` and the old
one back into this option, and every sealed credential opens again. The
rotation itself is upstream's (the dashboard's rotate endpoint); this option
is the revert window beside it, so the sequence is: rotate, hold the old key
here, then clear the option once the window closes.

Empty (the default) exports nothing, and a rotation is then one-way until
the operator restores the old value. The accepted shape is the key's own —
44 characters of the base64 alphabet plus one trailing `=` pad, which
decodes to exactly 32 bytes; anything else is refused with a line in
`logread -e 9router-go` naming the value, because a variable the vault would
only warn about is a setting that looks enabled and protects nothing. The
value is plain text in `/etc/config/9router-go` like every other option, so
set it on the CLI and clear it the same way; the LuCI page shows the field
but never stores it.

`data_dir` is the field with a shape to refuse rather than a range: every
consumer resolves it verbatim and only the empty string — the runtime's own
spelling for `/opt/9router` — is mapped to the default, so the page refuses a
submission that does not begin with `/` or that carries whitespace, with an
error naming the expected form. A relative path stored nothing the runtime could
use: postinst's `mkdir -p` ran it relative to `/`, and the keep-set pair named a
a path `sysupgrade` cannot reach.

## Router master key (ROUTER_MASTER_KEY)

The gateway encrypts stored provider credentials with envelope encryption
when `ROUTER_MASTER_KEY` holds a key: a random data-encryption key per
credential, wrapped under the master key
(`basechk/internal/vault/vault.go`). postinst fills `router_master_key`
once at install with the base64 of 32 random bytes — the KEK's own length
— and the init script exports it in exactly that shape: 44 base64
characters that decode to 32 bytes. Anything else — a key of another
length, a byte outside base64, a blob pasted from somewhere — is refused
with a line in `logread -e 9router-go`, because the gateway reads a
wrong-length key as unusable and would store credentials in plaintext
while the option looked set.

There is no fallback: with the option empty the vault stays disabled and
credentials are written in plaintext, and with a key that is lost every
sealed credential is permanently unrecoverable. Back the key up together
with the database it protects: `9router-go-backup` covers the database,
the key lives in `/etc/config/9router-go`, which a keep-settings
`sysupgrade` preserves.

## Updates: two paths, one version

| Path | Command | When to use |
| --- | --- | --- |
| package | `opkg install ./9router-go_<version>_<arch>.ipk` | default; the package owns the version |
| feed | `opkg update && opkg upgrade 9router-go` | only with a feed you registered (`9router-go-feed add <url>`); no public one is published |
| self-update | `9router-go update` | no feed registered, or a newer binary than the feed carries |

Self-update rewrites `/opt/9router/bin/9router-go` and records the version in
`/etc/9router-go/runtime-version`. The next `opkg upgrade` compares that record
with the package version and copies the package binary over the runtime copy
whenever the recorded version differs — a downgrade included, because the
comparison is an inequality and not a "newer" test. The package always wins, so
a device cannot be left running a build opkg did not install.

Set `auto_update='1'` to let the gateway check GitHub on its own. It is off by
default: on a router, an uncontrolled binary replacement is both a surprise and a
flash write.

How often it checks is its own setting:

```sh
uci set 9router-go.main.auto_update='1'
uci set 9router-go.main.auto_update_interval_hours='24'   # 0 = gateway default
uci commit 9router-go
/etc/init.d/9router-go restart
```

`auto_update_interval_hours` is exported as `AUTO_UPDATE_INTERVAL_HOURS` only
when it is a positive number. `0` (the default) exports nothing and leaves the
gateway's own interval in place, and a value that is not a whole number —
`daily`, `1.5`, an empty option — is ignored the same way, so an operator typo
never reaches the runtime. A value wider than five digits (more than eleven
years of checking) is read as the default `0` too, the same clamp `port`,
`mem_limit` and `nofile_limit` carry: the export test reads its operand as an
integer, and a 20-digit option makes it answer with an error rather than a
verdict, which logged the shell's complaint on every start while the option
silently did nothing and the LuCI page still showed the typed value. A shorter
interval means more GitHub requests and
more chances to pull a build you have not reviewed; the check only runs when
`auto_update` is `1`.

## Service control

```sh
/etc/init.d/9router-go start|stop|restart|status|enable|disable
/etc/init.d/9router-go sync_cron 0|1   # remove / install the probe cron entry
/etc/init.d/9router-go sync_backup_cron 0|1   # remove / install the scheduled-backup entry
/etc/init.d/9router-go warn_cron_absent   # re-print the no-cron warning; postinst runs it on install
logread -e 9router-go          # service log
wget -qO- http://127.0.0.1:20130/health   # only with the default host
wget -qO- http://[<host>]:<port>/health    # with host set to an IPv6 literal
```

`wget -qO- http://127.0.0.1:20130/health` works as written only with the default
host: the init script exports `HOST` only when the `host` option is non-empty, so
a box that left it unset (or set `0.0.0.0` / `::`) listens on every interface and
loopback reaches it. Any install that named a `host` has no loopback listener, and
that command is refused — use the address you bound instead,
`http://<host>:<port>/health`, with the brackets
(`http://[<host>]:<port>/health`) for an IPv6 literal, which busybox `wget` cannot
parse unbracketed. Setting `host` to a single address is how the dashboard is kept
off the LAN and how a reverse proxy in front of the gateway is named, so it is the
install most likely to be on that side of the line.

`status` answers `running` / `not running` from the process table, through the
`status_service` hook rc.common checks for. That hook name is the point: without
it rc.common falls back to procd's own status, which answers `running` for any
instance ubus still knows — including one whose process has exited, which is
exactly the window `9router-go-backup` creates while it copies the database.

procd restarts a crashed process at five-second intervals for as long as it keeps
crashing, so a binary that cannot start cannot stay down — but it also cannot
quietly give up: the restart loop is what the health check's throttle and the
port, host and mem_limit clamps exist to prevent, because the log fills either
way. A process that stays alive but stops answering is caught by the health
check, which is installed automatically:

```sh
uci get 9router-go.main.healthcheck          # 1 (default) or 0
uci get 9router-go.main.healthcheck_threshold # failures before restart, 3
# 0 (or any out-of-range value) is not a threshold: it is read as the shipped 3
# before the restart compare runs, so a stored 0 cannot make the probe restart
# the gateway on a single failure.
uci get 9router-go.main.healthcheck_timeout   # seconds per probe, 5
# 0 (or any out-of-range value) is not a timeout: it is read as the shipped 5
# before wget is called, so a stored 0 cannot give the probe a zero deadline.
# A probe may not run longer than the cron interval: any value above 60 is
# read as 60, so a long timeout can never block the scheduled backup
# behind the probe in crond's one-at-a-time queue.
uci get 9router-go.main.healthcheck_backoff  # minutes of quiet after a restart, 0
# a value wider than six digits is not a backoff: it is read as 0 (the default)
# before the quiet window is computed — the same clamp shape the threshold and
# timeout rows above describe.
```

Every boolean option — `enabled`, `healthcheck`, `auto_update`, `open_lan`,
`trust_proxy` — reads as its default when it is absent or empty, so an option a
LuCI form left blank, or a hand-edited `option enabled ''`, is the default and
never an error. The read matches the exact spellings: a value that is not
precisely `0` or `1` — `00`, `01`, `true` — takes the default too, because an
arithmetic test reads `00` as 0 and `01` as 1 and would answer a zero-padded
spelling with the opposite of what it says.

`sync_cron` is the only thing that writes the once-a-minute probe into
`/etc/crontabs/root`: `start_service` calls it on every start, `postinst` after
an install or upgrade, and `prerm` on removal. It compares the result with the
current table first, so the file is only rewritten and cron only restarted when
the entry actually changes — an upgrade that changes nothing costs no flash
write. Entries this package owns end in a comment tag (`# 9router-go:healthcheck`
or `# 9router-go:backup`) and removal matches the tag exactly: an operator line
that merely names a helper (`0 4 * * * /usr/bin/9router-go-backup --verify`) is
left alone, which is what the substring match before this tag got wrong. Three
consecutive `/health` failures restart the service; one is treated as load. The
counter lives in `/var/run`, so it costs no flash writes and resets on reboot.

The probe runs unless procd reports the service as stopped. A stopped
gateway is procd's business — it respawns a crash, and applies its own backoff to
a binary that cannot start — and the probe covering that case would restart it
every `healthcheck_threshold` minutes, bypassing the backoff. It also keeps the
probe quiet while `9router-go-backup` stops the gateway to copy the database,
which otherwise counts a deliberate stop as a failure and can restart the service
mid-copy.

A restart is not a recovery either. A gateway replaying a large database, or one
whose provider stalls during start, needs minutes to answer `/health`; probing
one minute after the restart counts `healthcheck_threshold` more failures and
restarts it again, every `healthcheck_threshold` minutes, forever — the restart
churn the threshold exists to prevent, with the gateway never given the time to
come up. `healthcheck_backoff` (minutes, `0` = off, the default) buys that time:
the restart that reaches the threshold writes the expiry epoch
(`now + minutes × 60`) into `/var/run/9router-go-healthcheck.backoff`, beside the
failure counter, and every run before it exits `0` quietly without probing. A
probe that succeeds clears the marker, so a gateway that came up early is
monitored again from the next minute. A non-numeric value is ignored, exactly as
`healthcheck_threshold` and `healthcheck_timeout` already are. The magnitude
bound has the same shape: a value wider than six digits is read as `0` (the
default) — the same clamp the threshold and timeout rows describe — so a stuck
key cannot arm a window the expiry compare cannot parse.

The gate reads `/etc/init.d/9router-go status` and skips only on a verdict that
names the service stopped (`not running` or `stopped`). Anything else — including
the help text a call returns on OpenWrt 18.06 and 19.07, where `status` is not a
registered rc.common action — is treated as "the gate cannot decide" and the probe
fires anyway, because a silently disabled watchdog costs a wedged gateway while a
redundant probe costs one HTTP request. A non-numeric `port` falls back to `20130`
in the probe rather than turning every check into a failed URL.

## Memory and file limits
```sh
uci set 9router-go.main.mem_limit='64'        # MiB, 0 = no limit (default)
uci set 9router-go.main.nofile_limit='4096'   # 0 = system default
uci commit 9router-go
/etc/init.d/9router-go restart
```
`mem_limit` is exported as `GOMEMLIMIT`, Go's **soft** heap ceiling: the garbage
collector works harder as the heap approaches it, instead of the process growing
until the router's OOM killer picks a victim. On a small router that victim is
often `sshd` or the kernel doing the flashing, so the ceiling protects more than
the gateway.

It is deliberately not an `RLIMIT_AS` (`procd_set_param limits as=…`). Go
reserves a large virtual address space up front, so an address-space limit
aborts the process at start-up while the actual heap is still small — the limit
that is supposed to protect the gateway would be what kills it. A malformed
value sets nothing at all rather than passing garbage through, because Go treats
an unparsable `GOMEMLIMIT` as a fatal start-up error. An oversized value is
clamped to `1048576` MiB and logged instead: Go also throws `fatal error:
malformed GOMEMLIMIT` on a number too large to parse, so the guard must bound the
magnitude as well as the syntax.

`nofile_limit` is an `RLIMIT_NOFILE` set through procd. Each proxied stream
holds one descriptor for the client socket and one for the upstream, so a busy
gateway reaches the default 1024 long before it is out of CPU. Both the soft and
the hard limit are set: procd leaves `rlim_max` at the inherited value when it is
omitted, and raising only the soft limit above it fails with `EINVAL`.

A fresh install and an upgraded install both start with `nofile_limit=4096`
from the packaged default, so an existing install picks up the raised limit on
its first restart after `opkg upgrade`. Setting the option to `0` restores the
system default (1024 on most images).

## JSON body limit

```sh
uci set 9router-go.main.max_json_body_mb='64'   # MiB, 0 = gateway default (10)
uci commit 9router-go
/etc/init.d/9router-go restart
```

The gateway buffers a whole JSON request body before it parses it, so the
ceiling is a memory bound, not a politeness one. `max_json_body_mb` is
exported as `MAX_JSON_BODY_SIZE_MB`, and it is the only ceiling an operator
has here: OpenWrt runs the service with no env and no `.env` file, so a
deployment whose largest request bodies exceed the default 10 MiB got a hard
`413` with no supported override.

The gateway reads a whole number of MiB between 1 and 1024 and treats
anything else as a boot failure, so the service mirrors that bound: a usable
value is exported, and a typo — `abc`, `0`, `2000`, a 20-digit number —
exports nothing and leaves a line in the log naming it, which keeps the worst
outcome at "the gateway's own ceiling still applies". `0` is the packaged
default and means "the gateway's own ceiling", so it is as silent as an
absent option. The media endpoints (`/audio/transcriptions`,
`/videos/generations`) carry a separate, larger limit of their own and are
not governed by this option.

## LAN firewall

```sh
uci set 9router-go.main.open_lan=1   # default 0: writes no extra rule
uci commit 9router-go
/etc/init.d/9router-go restart
```

When `open_lan` is `1` the init script writes one extra `uci-firewall` rule
(`9router-go-allow-lan`, `src=lan`, `proto=tcp udp`, `dest_port=<port>`,
`target=ACCEPT`, `enabled=1`). The section is anonymous — `uci add` writes an
unnamed `@rule`, so `firewall.9router-go-allow-lan` never resolves and the
`name` option is the only stable handle — and every section carrying that name
is repaired in place rather than duplicated: a duplicate left by an older
package is healed, so the same rule is never appended twice. Turning the option
back to `0` deletes every rule carrying that name, as does removing the package.
Nothing is opened automatically and nothing is forwarded from WAN; the rule is
LAN input only.

`open_lan=0` writes no rule of its own — it does not close anything. With the
default `host=''` the listener binds every interface, so the dashboard is
reachable wherever the `lan` zone accepts input, which is what OpenWrt does out
of the box. `host` is the switch that keeps it off the LAN: set
`host=127.0.0.1` (or bind a tunnel address such as `tailscale0`) to keep the
dashboard off the LAN entirely. `open_lan` then only decides whether the port
needs an explicit ACCEPT rule on top of that.

## Trusted proxies

```sh
uci set 9router-go.main.trust_proxy='1'                      # default 0
uci set 9router-go.main.trust_cloudflare='1'                 # default 0
uci set 9router-go.main.trusted_proxies='192.168.1.0/24'     # optional CIDR list
uci commit 9router-go
/etc/init.d/9router-go restart
```

The gateway takes the client IP from `X-Forwarded-For` / `X-Real-IP` only when
`TRUST_PROXY` or `TRUSTED_PROXIES` is in its environment, so an operator putting
the dashboard behind a LAN reverse proxy needs one of these: without it every
request looks like it came from the proxy, and the login rate limiter sees the
proxy's address as the client.

`trust_cloudflare='1'` exports `TRUST_CLOUDFLARE=true`, the gateway's separate
Cloudflare switch: it trusts the connecting-IP header set a Cloudflare
termination in front of the dashboard puts on the request, which
`trust_proxy` does not cover. It is the same security decision in every other
respect — a header anyone who can reach the port can send is a header that can
claim any client IP — so it is off by default and meant for a dashboard served
through Cloudflare.

`trust_proxy='1'` exports `TRUST_PROXY=true` and trusts the proxy ranges the
gateway already knows. `trusted_proxies` is a comma-separated list for a
proxy outside those ranges — an IPv4 or IPv6 CIDR, a bare address (read as
a `/32` or `/128`), or an IPv6 with its low 32 bits written as a dotted quad —
a space after the comma is fine — and it wins when both
are set. Each option is exported only when set, so an empty one exports
nothing and the gateway keeps its own default.

Every entry is checked before the export, the way every other guarded export
in the init script is. The gateway's own `ParseCIDRList` skips an entry it
cannot parse instead of failing, so an unguarded export trusted only the
parseable half of a hand-edited list while the option looked enabled: with
`trust_proxy` on, a range with a bad mask was silently untrusted and nothing
anywhere said so. A list carrying one entry that is not an address or CIDR is
refused whole — never half-exported — and the refusal names the entry in
`logread -e 9router-go`, so a mistyped mask is visible instead of a range
that quietly stops being trusted. The LuCI page refuses the same spellings
at write time, which is the same rule the service applies to a value a shell
or a hand edit put there.

The LuCI page accepts the same spellings: an IPv4/IPv6 CIDR, a bare address,
an IPv6 written with the low 32 bits as a dotted quad
(`2001:db8::192.168.1.1/64`, `::ffff:10.0.0.1`), and a list with spaces after
the comma, and it refuses anything else with an error next to the field
instead of storing it silently. Clearing the field and
saving deletes the option — an empty submission is the page's own
`uci delete` — which is how an operator removes a range again without a
shell, and how the "an empty one exports nothing" state above is reached from
the page. This field is deliberately the opposite of `jwt_secret` (under
Dashboard password): the list is what the gateway exports, so a Save that
kept the stored value would leave a range the operator deleted still trusted
behind an empty field, and the only way back would be the shell. A wrong entry
is the one case that changes nothing: the error keeps the stored list.

This one is a security decision, not a convenience. With the headers trusted,
anyone who can reach the port can claim any client IP — that is how the login
attempt bucket and the client-IP log get spoofed. The default is off, and
turning it on is for a proxy you control that sets the header: enable
`trust_proxy` only with a reverse proxy in front of the gateway, and prefer
naming that proxy's address in `trusted_proxies`.

## Cloudflare Workers AI

```sh
uci set 9router-go.main.cloudflare_account_id='0af7c3d2e5b6489fa1c4d7e6b2f80913'
uci commit 9router-go
/etc/init.d/9router-go restart
```

A Cloudflare Workers AI connection's transport URL carries `{accountId}` in
place of the account, and the gateway fills it from the connection's own
Account ID field first. `cloudflare_account_id` is the fallback the gateway
reads when that field is empty, exported as `CLOUDFLARE_ACCOUNT_ID`; with both
empty the gateway refuses the connection with a message naming the field, so
an operator routing through Cloudflare sets one or the other. Empty (the
default) exports nothing, which is the state every box ships in.

A Cloudflare account id is 32 hex characters, and the export checks exactly
that: the length test bounds the hex charset test, and a value of any other
length, or carrying a byte outside `0-9`, `a-f` and `A-F`, exports nothing and
leaves a line in `logread -e 9router-go` naming the refused value rather than
handing the gateway an account id it cannot use. The LuCI page refuses the same
spellings with an error beside the field, so what the page stores is what the
service exports.

## Web stealth executors

```sh
uci set 9router-go.main.gemini_web_plain_http='0'     # default 0: exports nothing
uci set 9router-go.main.deepseek_web_plain_http='0'   # default 0: exports nothing
uci set 9router-go.main.grok_web_plain_http='0'       # default 0: exports nothing
uci set 9router-go.main.opencode_plain_http='0'          # default 0: exports nothing
uci set 9router-go.main.opencode_v2_reference_fingerprint='0'  # default 0: exports nothing
uci commit 9router-go
/etc/init.d/9router-go restart
```

The gateway proxies the three web executors (`gemini-web`, `deepseek-web`,
`grok-web`) through a stealth transport that imitates a real browser's TLS
fingerprint. Each has a plain-HTTP escape hatch behind its own flag:
`gemini_web_plain_http`, `deepseek_web_plain_http` and `grok_web_plain_http`,
each exported only when it reads `1`, as
`GEMINI_WEB_PLAIN_HTTP=1` / `DEEPSEEK_WEB_PLAIN_HTTP=1` /
`GROK_WEB_PLAIN_HTTP=1`. The gateway compares each variable against the exact
`"1"`, so `0` (the packaged default) and any other spelling export nothing and
the stealth transport stays in place — an option no script can misread into a
half-enabled state.

Turn one on when its executor cannot reach its provider at all: a provider
that refuses the stealth transport's fingerprint otherwise makes that provider
unreachable, and plain HTTP is the transport that still works. It is a
fail-open, not a hardening — the request leaves the box without the browser
imitation — so each flag stays off until the operator's own provider forces
the choice. The three are independent: one executor's flag has no effect on
the other two.

The opencode executor carries the same pair of switches for itself:
`opencode_plain_http` and `opencode_v2_reference_fingerprint`, each exported
only when it reads `1`, as `OPENCODE_PLAIN_HTTP=1` /
`OPENCODE_V2_REFERENCE_FINGERPRINT=1` (both default `0`; every other spelling
exports nothing). The first sends the executor's requests as plain HTTP; the
second moves its v2 transport to the reference fingerprint. The same rule as
the three above: each is a fail-open an operator turns on only when its own
provider refuses the stealth fingerprint outright, and each is independent of
the others.

## GitHub mirrors (jailbreak import)

```sh
uci set 9router-go.main.github_api_mirror=''      # empty keeps api.github.com
uci set 9router-go.main.github_raw_mirror=''      # empty keeps raw.githubusercontent.com
uci commit 9router-go
/etc/init.d/9router-go restart
```

The dashboard's jailbreak importer reads jailbreak prompts from GitHub. The
gateway reads `GITHUB_API_MIRROR` and `GITHUB_RAW_MIRROR` as the base URLs in
front of `api.github.com` and `raw.githubusercontent.com`
(`internal/handlers/dashboard/jailbreak_import.go`), defaulting to GitHub, so
both options are opt-in: empty leaves GitHub itself in place.

A mirror base is a URL, not necessarily an origin — a gh-proxy base carries
the upstream path behind its host (`https://ghproxy.net/https://github.com`)
— so a value is exported when it starts `http://` or `https://` and is at
most 512 bytes. A value without that scheme, or past the bound, exports
nothing and leaves a log line naming it, rather than reaching the gateway as
a base whose next hop cannot be resolved. The two are independent: the API
mirror serves the collection lookups, the raw mirror serves the prompt file
fetches.

## External origin (SSO)

```sh
uci set 9router-go.main.base_url='http://192.168.1.10:20130'
uci commit 9router-go
/etc/init.d/9router-go restart
```

The gateway reads `BASE_URL` directly, and its `ssoBaseURLRequired` logic
makes the `oidc` start and the `saml` acs flows refuse the request when
`BASE_URL` is unset **and** the request did not arrive over TLS. An operator
whose dashboard origin is plain-LAN therefore has no reachable SSO login:
login is unreachable by configuration until the origin is named.

The option is an origin, not a link. The service exports it only when it is a
non-empty `http://` or `https://` value followed by letters, digits, `.`, `-`
and `:` — the same host charset the `host` option carries — so a pasted value
with whitespace, a path or any other byte exports nothing and leaves a line
in the log naming it, rather than being handed to the gateway as a redirect
origin it cannot use. Empty (the default) leaves `BASE_URL` unset.

## Antigravity OAuth app

```sh
uci set 9router-go.main.antigravity_oauth_client_id='<client id>'
uci set 9router-go.main.antigravity_oauth_client_secret='<client secret>'
uci commit 9router-go
/etc/init.d/9router-go restart
```

The gateway reads `ANTIGRAVITY_OAUTH_CLIENT_ID` and
`ANTIGRAVITY_OAUTH_CLIENT_SECRET` with `os.Getenv`
(`internal/handlers/oauth/antigravity.go`) and keeps the OAuth app it ships
with while either variable is empty or absent. Both options default to empty,
which exports nothing, so the packaged app stands until you point antigravity
at an app of your own — both are read together as one pair, and setting only
one still swaps that half.

No OAuth app credential is anywhere near 256 bytes long, so that is the bound
the service carries: a longer value is refused whole, exports nothing, and is
logged naming the option. The client id names the app and is not a secret; the
secret is the credential, and it sits in `/etc/config/9router-go` in plain
text — set it from the shell, not over a channel that logs commands.

## GitHub Copilot profile

```sh
uci set 9router-go.main.github_copilot_cli_version=''   # empty keeps the packaged version
uci set 9router-go.main.github_copilot_machine_id=''    # empty mints a per-start id
uci commit 9router-go
/etc/init.d/9router-go restart
```

The gateway talks to the Copilot endpoints with two values it reads from its
environment (`basechk/internal/providers/github_copilot_profile.go`):
`GITHUB_COPILOT_CLI_VERSION` is the `copilot/<version>` user agent it sends,
and `GITHUB_COPILOT_MACHINE_ID` is the `x-client-machine-id` header the real
CLI sends as one stable device id on every call. Both options are opt-in and
default to empty: empty exports nothing, the gateway keeps the Copilot CLI
version it packages, and it mints a device id of its own per process.

The version is exported only as a version token — a leading letter or digit,
then letters, digits, `.`, `_` and `-`, 1 to 32 characters, the gateway's own
guard (`safeCopilotVersionPattern`). A value outside it exports nothing and
leaves a log line naming it: the inference host answers an unrecognized
version with HTTP 466 `client_upgrade_required`, so a mistyped version fails
every Copilot request with an answer that names neither the option nor the
router.

The machine id is exported only as a UUID — 36 characters in the 8-4-4-4-12
groups, every byte a hex digit or one of the four dashes. The gateway writes
this value into a request header with no check of its own, so an arbitrary
string would become the header on every call; the shape check is the router's,
and it is what keeps a pasted value out of an outbound header.

## Azure OpenAI

```sh
uci set 9router-go.main.azure_endpoint='https://my-resource.openai.azure.com'
uci set 9router-go.main.azure_api_version='2024-10-01-preview'
uci set 9router-go.main.azure_deployment='gpt-4'
uci commit 9router-go
/etc/init.d/9router-go restart
```

The gateway reads the three Azure OpenAI settings from the environment
(`provider_azure.go`: `AZURE_ENDPOINT`, `AZURE_API_VERSION`,
`AZURE_DEPLOYMENT`) and applies its own fallback when a variable is unset —
`https://api.openai.com` for the endpoint, `2024-10-01-preview` for the
api-version, and the model's own name for the deployment. On OpenWrt, where
there is no `.env` and no environment file, these three UCI options are the
only way to name them, so an operator with an Azure account had no way to
point the executor at their resource at all.

All three default to empty, which exports nothing and keeps the gateway's own
values — the state a box with no Azure account ships in, and one a LuCI form
that never wrote the field reads the same way. The endpoint is exported only
when it is an `http://` or `https://` URL whose bytes are the ones a URL
carries — letters, digits, `.`, `-`, `:` and the `/` an API-management
gateway prefixes — so a scheme-less value, a scheme with no host, whitespace
or a query string's `?` exports nothing and leaves a line in the log naming
it. The api-version and the deployment are bounded at 64 characters, Azure's
own limit for a deployment name, and a longer value exports nothing the same
way: the two go
into the request's query string and path segment, so a value wider than a
real one is a URL nobody can call. The LuCI page carries the same rules, so
a spelling the service would drop is refused beside the field instead of
being stored.

## Zcode client identity

```sh
uci set 9router-go.main.zcode_identity_platform='linux-amd64'
uci set 9router-go.main.zcode_identity_app_version='1.2.3'
uci set 9router-go.main.zcode_identity_release_channel='stable'
uci set 9router-go.main.zcode_identity_language='zh-CN'
uci set 9router-go.main.zcode_identity_timezone='Asia/Shanghai'
uci set 9router-go.main.zcode_identity_os_version='OpenWrt_23.05'
uci set 9router-go.main.zcode_identity_session_seed='a-seed-of-your-own'
uci commit 9router-go
/etc/init.d/9router-go restart
```

## Upstream proxy

```sh
uci set 9router-go.main.upstream_proxy='http://lan:3128'
uci set 9router-go.main.upstream_no_proxy='192.168.1.0/24,127.0.0.1'
uci commit 9router-go
/etc/init.d/9router-go restart
```

The gateway reads the seven Zcode client-identity variables with `zcodeEnvOr`
— `os.Getenv` plus a `TrimSpace` and a fallback
(`basechk/internal/proxy/executor/zcode.go`) — and applies its own default
when a variable is unset: `unknown` for the app version, the runtime's own
`GOOS-GOARCH` for the platform, `production` for the release channel, `en` for
the language, `UTC` for the timezone, `unknown` for the os version, and
`9router-zcode` as the session seed. Six of them are written into the
start-plan request headers (`zcodeLLMHeaders`: `x-zcode-app-version`,
`x-platform`, `x-release-channel`, `x-client-language`, `x-client-timezone`,
`x-os-version`), and the seed keys the HMAC every session id is derived from
(`zcodeSessionID`). On OpenWrt there is no `.env` and no environment file, so
these seven UCI options are the only way to name them.

All seven default to empty, which exports nothing and keeps the gateway's own
values — the state every box ships in, and the one a LuCI form that never
wrote the field reads the same way. A value is exported only when it is one
line of at most 128 bytes (256 for the seed, which keys the HMAC) of letters,
digits, `.`, `:`, `/`, `_` and `-`: these values land in request headers, so a
newline or any other byte is refused whole, exports nothing, and leaves a line
in the log naming the option. Leading and trailing blanks are trimmed, the way
the gateway's own read trims them. The LuCI page carries the same rules, so a
spelling the service would drop is refused beside the field instead of being
stored; the seed is a password field and an untouched Save keeps the stored
one, because replacing it changes every session id the gateway derives.

The gateway's net/http transport dials every upstream call through
`ProxyFromEnvironment`, and `syncEnvFromViper` mirrors `ALL_PROXY` into the two
http(s) variables (`config.go`), so all three point at the same proxy. On
OpenWrt — where there is no `.env` and no environment file — `upstream_proxy`
and `upstream_no_proxy` are the only way to reach a provider through a parent
proxy at all: a provider gateway that blocks everything else, a tunnel, or an
HTTPS-inspecting image each need it, and its absence leaves the gateway dialing
providers directly (the packaged default).

`upstream_proxy` is a URL the transport dials, so the export requires an
`http://`, `https://` or `socks5://` scheme and is bounded at 512 bytes — longer
than any real proxy address. A scheme-less value (which nothing on this side
would prefix), another scheme, or a value past the bound exports nothing and
leaves a log line naming it, rather than reaching the transport as a proxy that
fails every upstream call. `upstream_no_proxy` is a comma-separated list of the
hosts reached without the proxy — the router's own LAN first, so a dashboard
reached over the LAN is never looped through the parent proxy — and its guard
is the 512-byte length bound alone, because a host list is not a URL. The two
are independent: a proxy with no bypass list sends every upstream call through
it, the dashboard and logd included. The LuCI page carries the same rules, so a
spelling the service would refuse is refused beside the field.

## Jailbreak import from private networks

```sh
uci set 9router-go.main.jailbreak_import_allow_private='1'
uci commit 9router-go
/etc/init.d/9router-go restart
```

The jailbreak importer fetches the repository URL you give the dashboard,
and it refuses a host that resolves inside the router's own networks —
loopback, the LAN, any RFC1918 range — because the dashboard hands every
authenticated admin that fetch, and a private address is a service no WAN
client can reach. `jailbreak_import_allow_private` is the switch for an
operator whose jailbreak repository lives on their own network: `1`
exports `JAILBREAK_IMPORT_ALLOW_PRIVATE=1`
(`jailbreak_import.go:84` reads the exact "1"), `0` (the default) exports
nothing, and any other spelling — `yes`, `true`, an empty field — reads as
off rather than as an error. Turning it on widens what an authenticated
admin page can reach, so leave it off on a router whose dashboard is
exposed beyond the LAN.

## OAuth app overrides

```sh
uci set 9router-go.main.codex_oauth_client_id='<client id>'
uci set 9router-go.main.codex_oauth_client_secret='<client secret>'
uci set 9router-go.main.github_oauth_client_id='<client id>'
uci set 9router-go.main.github_oauth_client_secret='<client secret>'
uci set 9router-go.main.gemini_cli_oauth_client_id='<client id>'
uci set 9router-go.main.gemini_cli_oauth_client_secret='<client secret>'
uci set 9router-go.main.xai_oauth_client_id='<client id>'
uci set 9router-go.main.xai_oauth_client_secret='<client secret>'
uci set 9router-go.main.qoder_oauth_client_id='<client id>'
uci set 9router-go.main.qoder_oauth_client_secret='<client secret>'
uci set 9router-go.main.qoder_cn_oauth_client_id='<client id>'
uci set 9router-go.main.qoder_cn_oauth_client_secret='<client secret>'
uci set 9router-go.main.qoder_team_oauth_client_id='<client id>'
uci set 9router-go.main.qoder_team_oauth_client_secret='<client secret>'
```

The gateway reads each pair as `<PROVIDER>_OAUTH_CLIENT_ID` /
`<PROVIDER>_OAUTH_CLIENT_SECRET` with `os.Getenv`
(`internal/providers/oauth.go`: codex, github, gemini-cli, xai, qoder,
qoder-cn, qoder-team) and keeps the app it ships with while the variable is
empty or absent. On OpenWrt, where there is no `.env` and no environment
file, these fourteen UCI options are the only way to point a provider at an
OAuth app of your own.

The app each pair overrides, so you can tell an override from the default:
codex ships `app_EMoamEEZ73f0CkXaXp7hrann` with no secret, github ships
`Iv1.b507a08c87ecfe98` with no secret, gemini-cli ships its own
`681255809395-….apps.googleusercontent.com` id and secret, and xai ships its
own UUID id with no secret. qoder, qoder-cn and qoder-team ship no app at
all — the gateway reads their variables with an empty fallback — so these
fourteen options are the only place on OpenWrt an app for any of the seven
providers can be named.

Each pair defaults to empty, which exports nothing and keeps the packaged
app: an empty option and an absent one are the same state to the gateway,
so a LuCI form that never wrote the field reads the same way. Both halves
are read independently, so setting only the id still swaps that half. No
OAuth app credential is anywhere near 256 bytes long, so that is the bound
the service carries: a longer value is refused whole, exports nothing, and
is logged naming the option. The client id names the app and is not a
secret; the secret is the credential, and it sits in
`/etc/config/9router-go` in plain text — set it from the shell, not over a
channel that logs commands. The LuCI page carries the same bound beside each
field.

## Desktop app paths

```sh
uci set 9router-go.main.minimax_desktop_data_dir='/mnt/sda1/9router/desktop'
uci set 9router-go.main.autoclaw_snapshot='/mnt/sda1/9router/state/autoclaw-credits.json'
uci commit 9router-go
/etc/init.d/9router-go restart
```

## CodeBuddy and Cline OAuth apps

```sh
uci set 9router-go.main.codebuddy_cn_oauth_client_id='<client id>'
uci set 9router-go.main.codebuddy_cn_oauth_client_secret='<client secret>'
uci set 9router-go.main.codebuddy_intl_oauth_client_id='<client id>'
uci set 9router-go.main.codebuddy_intl_oauth_client_secret='<client secret>'
uci set 9router-go.main.cline_oauth_client_id='<client id>'
uci set 9router-go.main.cline_oauth_client_secret='<client secret>'
```

The gateway reads each pair with `envOr` (`internal/providers/oauth.go`:
`CODEBUDDY_CN_OAUTH_CLIENT_ID` / `CODEBUDDY_CN_OAUTH_CLIENT_SECRET`,
`CODEBUDDY_INTL_OAUTH_CLIENT_ID` / `CODEBUDDY_INTL_OAUTH_CLIENT_SECRET`,
`CLINE_OAUTH_CLIENT_ID` / `CLINE_OAUTH_CLIENT_SECRET`) and keeps the app it
ships with while a value is empty. On OpenWrt, where there is no `.env` and
no environment file, these UCI options are the only way to point a
provider's token exchange at an OAuth app of your own.

All six default to empty, which exports nothing — the state a box ships in,
and one a LuCI form that never wrote the field reads the same way. Each pair
is read as one pair, and setting only one half still swaps that half. No
OAuth app credential is anywhere near 256 bytes long, so that is the bound
the service carries: a longer value is refused whole, exports nothing, and is
logged naming the option. The client ids name their apps and are not
secrets; the secrets are the credentials, and they sit in
`/etc/config/9router-go` in plain text — set them from the shell, not over a
channel that logs commands. The LuCI page carries the same rules, so a
spelling the service would drop is refused beside the field instead of being
stored.

## GitHub token

```sh
uci set 9router-go.main.github_token='ghp_…'
uci commit 9router-go
/etc/init.d/9router-go restart
```

The dashboard's jailbreak importer and its skills search both read
`api.github.com` with a bearer token taken from `GITHUB_TOKEN`
(`jailbreak_import.go:85`, `skills_search.go:126`), each with a
`TrimSpace` around the variable. The token exists for the quota: the API
allows 60 anonymous requests an hour and 5,000 with a token, so a library
that follows several collections exhausts the anonymous quota on the third
pass and every source after that answers `403`. On OpenWrt, where there is
no `.env` file, this option is the only way to set it.

Empty — the default — exports nothing and every call stays anonymous. A set
value is exported only when it is one word of the token alphabet — letters,
digits, `.`, `_` and `-` — no longer than 256 bytes, which is far above every
token GitHub issues (a fine-grained `github_pat_` at 93 characters). A value
carrying whitespace, any other byte or a longer run than 256 exports nothing
and leaves a line in `logread -e 9router-go` naming it, because a token
carrying a stray byte fails with `401` on every call — a setting that looks
enabled and authenticates nothing. The value is a credential and sits in
`/etc/config/9router-go` in plain text: rotate it from GitHub and clear the
option afterwards the way `initial_password` is cleared.

## Loopback URL for CLI tools

```sh
uci set 9router-go.main.anthropic_base_url='http://127.0.0.1:20130'
uci set 9router-go.main.ninerouter_url='http://127.0.0.1:20130'
uci commit 9router-go
/etc/init.d/9router-go restart
```

The gateway's CLI-tools page reads `ANTHROPIC_BASE_URL` and `NINEROUTER_URL`
to report whether a tool is configured to use the gateway
(`claudeHas9Router`, `internal/handlers/media/clitools.go` in the gateway:
each is a plain string checked only for non-emptiness), and the connect flow
writes the value into the tool's own settings file. A value that is not an
http(s) URL is therefore a broken client config the operator cannot see from
the router. On any box that runs the CLI tool next to the gateway the loopback
URL is the right value; a tool that runs elsewhere needs the gateway's
reachable origin.

Empty (the default) exports nothing and the tools read as unconfigured — the
state a fresh install ships in. A value is exported only when it is an
`http://` or `https://` URL followed by letters, digits, `.`, `-`, `:`, `/`
and `_`, at most 256 bytes — the same rule the LuCI page enforces — so a
pasted value with whitespace, a query string or any other byte exports
nothing and leaves a line in the log naming it, rather than being written
into a client config. A URL longer than 256 bytes is refused on the same
rule: it is a paste, not a loopback address.

## Kiro

```sh
uci set 9router-go.main.kiro_create_response='auto'
uci set 9router-go.main.kiro_integrity_gate='off'
uci commit 9router-go
/etc/init.d/9router-go restart
```

The Kiro executor reads two variables from the environment, and on OpenWrt
— where there is no `.env` and no environment file — these two UCI options
are the only way to name them.

`KIRO_CREATE_RESPONSE` decides how the executor speaks the CreateResponse
API. It is read after `NINEROUTER_KIRO_CREATE_RESPONSE`
(`kiro_createresponse.go`) and takes `auto` (the executor's own default),
`always` or `off`; every other spelling is mapped back to `auto` by the
executor itself. Empty — the default — exports nothing and keeps `auto`,
and the init script exports only the three mode words above: a value the
executor would silently read as its default is refused here rather than
exported as a variable that looks chosen and means the default. The LuCI
field is a list of exactly those three spellings.

`KIRO_INTEGRITY_GATE` decides whether a Kiro turn is buffered to the end
before its tool calls are emitted (`kiro_normalize.go`). The gate exists
because Kiro fragments one tool call across frames, so the arguments are
only complete at end of stream; buffering costs the whole turn's latency
before the client sees a tool call. The gate is on by default, so
`kiro_integrity_gate` is a disable switch: empty exports nothing and keeps
it on, and the init script exports only the executor's own off words —
`off`, `0`, `false`, `no` and `disabled`, all of which the executor reads
the same way. The LuCI field lists those spellings.

## Antigravity Code

```sh
uci set 9router-go.main.agy_path='/opt/agy/agy'
uci set 9router-go.main.agy_acp_data_dir='/opt/9router/agy-acp'
uci set 9router-go.main.agy_acp_pool='1'
uci commit 9router-go
/etc/init.d/9router-go restart
```

The ACP executor reads `AGY_PATH` and `AGY_ACP_DATA_DIR` from the
environment (`acp/agy/turn.go`, `acp/agy/agy_acp.go`) and falls back to the
image's own binary and state directory while either is empty or absent. On
OpenWrt, where there is no `.env` and no environment file, these two UCI
options are the only way to point it at an `agy` of your own. Both default
to empty, which exports nothing — the same state an unset variable already
means to the gateway — and a LuCI field that never wrote the value reads
the same way.

Each is exported only as an absolute path: every consumer resolves the
value against the gateway's procd cwd (`/`), so a relative value lands
nowhere and prints nothing about it. A refused value exports nothing and
leaves a line in the log naming it, and the LuCI page refuses the same
spelling beside the field, so what the page stores is what the service
exports.

The pool kill switch has the opposite shape: the gateway disables the ACP
pool on `"0"` or `"false"` (`acp/agy/pool.go`) and runs it otherwise, so
`agy_acp_pool '1'` — the default — exports nothing and only `'0'` exports
`AGY_ACP_POOL=false`. A value that is neither, empty included, reads as the
default, so the pool an operator never touched keeps running.
The gateway reads two desktop-app paths from the environment, and on OpenWrt
— where there is no `.env` and no environment file — these two UCI options are
the only way to name either.

`MINIMAX_DESKTOP_DATA_DIR` tells mcodelease's `ResolveDataDir`
(`internal/proxy/executor/mcodelease/mcodelease.go`) which desktop install a
lease connection borrows its sign-in from. The per-connection override wins,
then this variable, then the default install location; the value is resolved
with `filepath.Clean` and a relative one is answered with
`dataDir must be an absolute path.`, so the lease fails on a value that looks
almost like a path. Empty — the packaged default — exports nothing and the
default install location stands.

`AUTOCLAW_SNAPSHOT` tells the dashboard's AutoClaw credits handler
(`internal/handlers/dashboard/autoclaw_credits.go`) which snapshot file to
serve; the default is the one the collector writes under the operator's home.
The endpoint answers 404 when the file is absent, which the dashboard renders
as "no card", so an unwatched path is a missing card rather than a broken one.

Both are paths the gateway resolves on its own, so the service refuses a
relative value and one past 256 bytes, logs the refusal naming the option, and
exports nothing — a procd instance's working directory is `/`, which is where
a relative value would otherwise be read. The LuCI page carries the same rule,
so a spelling the service would drop is refused beside the field instead of
being stored.

## Prompt injection guard

```sh
uci set 9router-go.main.injection_guard='1'   # default 1: exports nothing
uci commit 9router-go
/etc/init.d/9router-go restart
```

The gateway ships a prompt-injection guard that screens the content reaching
it from outside the operator — documents fetched on its behalf, tool results,
imported chat histories — for instructions that try to steer the model, and
it is armed whenever nothing tells it otherwise.
`internal/app/params.go` reads it as `NoInjectionGuard = INJECTION_GUARD_DISABLED
== "true"`, so the variable names the off state, and `injection_guard` is the
UCI flag for it: `1` (the packaged default) and every spelling that is not `0`
export nothing and leave the guard armed, and `0` exports
`INJECTION_GUARD_DISABLED=true` and turns the guard off.

Turning it off is a fail-open, not a compatibility switch: an instruction that
arrives inside a retrieved page or a tool result then reaches the model the
same way a typed one does, and nothing in the gateway stops it. Leave it on
unless every document, feed and tool result the dashboard reaches is one you
control. The LuCI page carries the same flag, so the page state and the
service can never disagree.

## Force fallback

```sh
uci set 9router-go.main.force_fallback='0'
uci commit 9router-go
/etc/init.d/9router-go restart
```

The gateway answers a request with the fallback message instead of a provider
error when every provider it knows is unavailable — and only when
`FORCE_FALLBACK_ON_ALL_UNAVAILABLE` reads `"true"`
(`handlers/chat/force_fallback.go`, `EqualFold`). On OpenWrt, where there is
no `.env` and no environment file, this option is the only way to set it:
`'1'` exports `FORCE_FALLBACK_ON_ALL_UNAVAILABLE=true`, and `'0'` — the
default — exports `FORCE_FALLBACK_ON_ALL_UNAVAILABLE=false`, which the gateway
reads the same way as an unset variable. A value that is neither `0` nor `1`
reads as the default, and the LuCI page carries the same flag, so what the
page stores is what the service exports.

## ZCode plan

```sh
uci set 9router-go.main.zcode_oauth_origin='https://zcode.z.ai'
uci set 9router-go.main.zcode_plan_jwt=''
uci commit 9router-go
/etc/init.d/9router-go restart
```

The ZCode device-code login calls the z.ai endpoints, and the plan lane
sends a bearer token with every request. Two UCI options carry both from
the router instead of a dashboard connection: the flow reads
`ZCODE_OAUTH_ORIGIN` as the base it calls
(`internal/handlers/oauth/zcode_device.go`: `zcodeOAuthOrigin`, which
defaults to `https://zcode.z.ai` while the variable is empty or absent),
and the executor reads `ZCODE_PLAN_JWT` as the token it sends when no
dashboard connection carries one (`internal/proxy/executor/zcode.go`:
`zcodeResolveJWT`). On OpenWrt, where there is no `.env` and no
environment file, these two options are the way to point the lane at
another origin or to hand it a token by hand.

Both default to empty and export nothing — the state a fresh box ships in,
and what an unset variable already means to the gateway.

`zcode_oauth_origin` is exported only as an origin: `http://` or `https://`
and a host, with no path and no trailing slash — the same rule
`base_url` carries. The flow appends its own paths
(`/api/v1/oauth/cli/init`), so a pasted URL carrying one calls a doubled
path, and a value carrying whitespace is a broken request the operator
cannot see from the router. A refused value exports nothing and leaves a
line in the log naming it, and the LuCI page refuses the same spellings
beside the field.

`zcode_plan_jwt` is an opaque bearer token the executor writes into an
`Authorization` header verbatim (`zcodeDoRequest`:
`headers["authorization"] = "Bearer " + jwt`), so the export is guarded
only by magnitude: no plan JWT is anywhere near 256 bytes, a pasted blob
that long is a config error, and the refusal is logged naming the option.
The LuCI page stores both with the same rules, so what the page accepts is
what the service exports.

## Extra CA bundle

```sh
uci set 9router-go.main.extra_ca_certs='/etc/9router-go/extra-ca.pem'
uci commit 9router-go
/etc/init.d/9router-go restart
```

The gateway loads an extra CA bundle beside the system roots when
`NODE_EXTRA_CA_CERTS` names one (`proxy/gzip_request.go`,
`freebuff_identity.go`): the variable is a plain present/absent switch,
and its value is the bundle's own path. An image whose upstreams use a
private CA — a corporate proxy's re-signed endpoint, an internal
registry — needs the bundle named here, and on OpenWrt there is no
`.env` and no environment file, so this UCI option is the only way to
name it. The default is empty, which exports nothing and keeps the
system roots, and a LuCI field that never wrote the value reads the
same way.

The value must be an absolute path under the configured `data_dir` or
`/etc` — `/etc/ssl/certs/`, beside the system bundle files, is the
natural place for a router operator — and at most 256 bytes. `/tmp` is
refused because it is RAM and the bundle would be gone on reboot. A
refused value exports nothing and leaves a line in the log naming it,
and the LuCI page refuses the same spelling beside the field, so what
the page stores is what the service exports. A bundle outside the keep
list is not carried by a "keep settings" flash: list its path in
`/etc/sysupgrade.conf` if it has to survive one.

## MITM root CA

```sh
uci set 9router-go.main.no_install_ca='1'
uci commit 9router-go
/etc/init.d/9router-go restart
```

The gateway mints its own MITM root CA and saves it under the data
directory (`EnsureRootCA`, `internal/mitm/cert.go`), then hands the
certificate to the system trust store: on Linux that is a `sudo cp` into
`/usr/local/share/ca-certificates/9router-mitm-root.crt` followed by
`sudo update-ca-certificates`. OpenWrt has neither that directory nor
`sudo`, so the install fails on every boot and prints a warning the
operator cannot act on. `no_install_ca '1'` exports `NO_INSTALL_CA=1`
(`cert.go` compares against the exact "1") and the gateway skips that
step: it still generates and saves the CA and still serves leaf
certificates signed by it, so the interception the gateway needs for
itself keeps working — nothing outside the gateway trusts the CA until
you install the saved certificate into the client by hand. `0` (the
default) exports nothing, and any other spelling — `yes`, `true`, an
empty field — reads as off rather than as an error, so the LuCI page and
the service agree on what the field stores.

## MiniMax Code timeouts

```sh
uci set 9router-go.main.minimax_headers_timeout_ms='60000'
uci commit 9router-go
/etc/init.d/9router-go restart
```

The MiniMax Code regions (`minimax-code`, `minimax-code-global`) hold
response headers until generation finishes, which outlives the shared
two-minute response-header bound every other provider waits. The gateway
reads `MINIMAX_CODE_RESPONSE_HEADERS_TIMEOUT_MS` — a whole number of
milliseconds — to raise that wait for those two lanes alone
(`constants/transport.go`), instead of weakening the bound for every
provider.

`minimax_headers_timeout_ms '0'` — the default — exports nothing and keeps
the gateway's own bound; a positive whole number is exported as the
variable above. An empty or non-numeric value reads as `0` and exports
nothing, so a LuCI field that never wrote the value leaves the default in
place. A value above the gateway's 30-minute ceiling clamps there rather
than failing, which is why the init passes the number through — and why the
LuCI page refuses a larger number beside the field.

## Profiling

```sh
uci set 9router-go.main.pprof='0'
uci commit 9router-go
/etc/init.d/9router-go restart
```

The gateway can expose the Go runtime's profiling endpoint at
`/debug/pprof` — goroutine, heap, block and CPU profiles — which is how a
wedged instance is told apart from a slow one. It is registered only when
`PPROF_ENABLED` reads `"true"` (`handlers/router.go`, `EqualFold`), and it
hands those profiles to anyone who can reach the gateway, so it ships off:
`pprof '0'` — the default — exports nothing and the endpoint is not
registered. `'1'` exports `PPROF_ENABLED=true` for one diagnostic session;
turn it back off afterwards. While it is on, keep the bind address on localhost
(the default `host ''` binds the loopback) — with `open_lan` set or a
non-loopback `host`, every device on that network can read the profiles.
A value that is neither `0` nor `1` reads as the default, and the LuCI
page carries the same flag, so what the page stores is what the service
exports.

## Qoder model queue wait

```sh
uci set 9router-go.main.qoder_model_queue_max_wait_ms='45000'
uci commit 9router-go
/etc/init.d/9router-go restart
```

A Qoder request that finds every model slot busy waits in the queue, and
the gateway bounds that wait with `QODER_MODEL_QUEUE_MAX_WAIT_MS` — a
whole number of milliseconds (`qoder_queue.go`). `0` — the default —
exports nothing and keeps the gateway's own bound; a positive whole
number is exported as the variable. An empty or non-numeric value reads
as `0`, so a LuCI field that never wrote the value leaves the default in
place, and a value past seven digits is refused with a log line — a
paste error, not a wait — which is why the LuCI page refuses a larger
number beside the field.

## Update channel

```sh
uci set 9router-go.main.update_repo=''            # 'owner/repo' the gateway checks
uci set 9router-go.main.update_url=''             # version manifest URL
uci set 9router-go.main.upstream_api_base=''      # base in front of api.github.com
uci commit 9router-go
/etc/init.d/9router-go restart
```

The gateway's updater reads a channel from the environment
(`internal/updater/updater.go`): `UPDATE_URL` for the version manifest,
`UPDATE_REPO` for the `owner/repo` the GitHub Releases API is called for, and
`UPSTREAM_API_BASE` for the base in front of `api.github.com`. Each has its
own built-in default — the packaged manifest, `luqman-v1/9router-go`, and
`https://api.github.com` — so an empty option (the default) exports nothing
and the gateway keeps its own channel. On a router there is no `.env` and no
environment file, so these three UCI options are the only way to redirect a
fork's update check, or to point the API base at a mirror that a box can
actually reach.

The three guard shapes differ because the values do. `update_repo` is one
`owner/repo` slug the gateway builds
`https://api.github.com/repos/<repo>/releases/latest` from, so only the bytes
a slug carries — letters, digits, `.`, `_`, `-` and `/` — and at most 128 of
them are exported; a value with whitespace or a query string in it exports
nothing and leaves a log line naming it. `update_url` is a manifest URL that
carries a path behind its host (the packaged one names `version.json`), and
`upstream_api_base` is a base a mirror may carry a path behind too, so both
are exported only when they start `http://` or `https://` and are at most 512
bytes. The LuCI page validates with the same rules, so a spelling the service
would drop is refused beside the field instead of being stored.

**These settings do not change what opkg installs.** With `auto_update='0'`
(the default) the gateway checks for an update on its own schedule but never
applies it: the package owns the version, and `opkg upgrade` remains the way
a new one arrives. Set `auto_update='1'` first (see above) when you want the
channel to matter — and read it as a decision to replace
`/opt/9router/bin/9router.go` on its own, over a flash write. On a box that
stays on the package channel, leave all three empty.

## Project onboarding

```sh
uci set 9router-go.main.onboard_max_attempts='3'
uci set 9router-go.main.onboard_retry_delay_ms='500'
uci commit 9router-go
/etc/init.d/9router-go restart
```

The gateway reads `ONBOARD_MAX_ATTEMPTS` and `ONBOARD_RETRY_DELAY_MS` from
its environment when a project onboarding step fails and is retried
(`antigravity_project.go`). Both options default to `0`, which is the
gateway's own number of attempts and its own delay between them, so a fresh
install exports neither and onboarding is left exactly as the gateway
ships it.

Each is exported only as a whole number — four digits for the attempts,
seven for the milliseconds — and a value that is empty, non-numeric or
wider than that is dropped back to `0` rather than handed to the runtime:
the init script's range comparison cannot parse it, so every start would
otherwise print the shell's own error about the option. `0` is also what an
unset variable means to the gateway, so an option no page ever wrote reads
the same way. The LuCI page carries the same bounds beside the two fields,
so what the page stores is what the service exports.

## Database on a USB mount

```sh
uci set 9router-go.main.db_path='/mnt/sda1/9router/data.sqlite'
uci commit 9router-go
/etc/init.d/9router-go restart
```

The gateway resolves the database through `DATABASE_URL` and then `DB_PATH`,
with `DATA_DIR/db/data.sqlite` as the default, and it creates the directory
holding the file itself. `db_path ''` (the default) exports nothing and the
packaged layout stands; a value is exported as `DB_PATH` and is the only way
to keep the database off flash when the router's own storage is too small.

The keep set follows the file. `9router-go.keep.d` is static and names the
default `/opt/9router/db`, so postinst appends the directory holding
`db_path` to `/etc/sysupgrade.conf` beside the uploads directory, and the pair
it wrote is recorded in `/etc/9router-go/sysupgrade-data-dir`. Moving
`db_path` replaces the recorded directory on the next install; clearing the
option removes the entry and the record, because the keep.d drop-in covers
the default path again. The uploads directory is not appended when it is the
default one the drop-in already names.

A `db_path` with no directory of its own — a bare name, or a path with no
second slash — leaves the keep pair at the default: sysupgrade keeps
directories, and there is nothing worth naming for a file at the root or
relative to the working directory. Set `data_dir` instead if the whole state
should move.

`db_path` also has a shape to refuse: the page refuses a submission that
does not begin with `/` or that carries whitespace, with an error naming the
expected form, because a relative value is stored and exported verbatim as
`DB_PATH` for the gateway to resolve against its working directory, and the
keep set never follows it.

## Output modes

```sh
uci set 9router-go.main.output_rtk='1'         # default 1: exports RTK_ENABLED
uci set 9router-go.main.output_caveman='0'     # default 0: exports nothing until 1
uci set 9router-go.main.output_ponytail='0'    # same
uci set 9router-go.main.output_adhd='0'        # same
uci commit 9router-go
/etc/init.d/9router-go restart
```

The gateway shapes its answers with four output modes read from the
environment (`internal/app/params.go`): `RTK_ENABLED`, `CAVEMAN_ENABLED`,
`PONYTAIL_ENABLED` and `ADHD_ENABLED`. On OpenWrt, where there is no `.env`
and no environment file, these four UCI options are the only way to set them.

The four do not read the environment the same way. `RTK_ENABLED` is a
tripwire — anything but the exact `"false"` is enabled — so it ships on:
`output_rtk 1` (the packaged default) exports `RTK_ENABLED=true` and
`output_rtk 0` exports the exact `RTK_ENABLED=false`, because an unset
variable would be read as on. `CAVEMAN_ENABLED`, `PONYTAIL_ENABLED` and
`ADHD_ENABLED` are enabled only by the exact `"true"` and ship off, so a `1`
exports `CAVEMAN_ENABLED=true` and the packaged `0` exports nothing —
absent is the state every box ships in.

Every one is a boolean with the same guard the other options carry: an empty
or non-boolean read is the option's own default (`1` for `output_rtk`, `0` for
the other three), never a shell error, and a LuCI field left blank reads the
default rather than storing a value. The modes change the shape of the
gateway's answers, not which provider is reachable, so flipping one has no
reachability side — but they do change what every API and dashboard response
looks like, so turn one on because you want that shape, not as a fix for a
failing request.

## Backup before a flash

```sh
9router-go-backup save                  # /etc/9router-go/backup/data.sqlite
9router-go-backup save /tmp/usb/data.sqlite
9router-go-backup restore [file]        # keeps the replaced file as *.before-restore
9router-go-backup list
```

`save` writes to the one file argument it is given: a second argument is refused
with the usage line and exit status 1, before anything is copied.

`restore` rotates the rollback instead of overwriting it: the replaced database
lands in `<db>.before-restore` and the one it replaced in
`<db>.before-restore.1`, so a second restore from another wrong backup leaves
both way-backs standing. Two generations are kept and older ones dropped — every
copy is the size of the database, and a router's flash is the constraint. Neither
name matches the prune's glob, so neither is ever counted as a backup. A backup
with no bytes is refused instead of restored: a zero-byte file is what a copy
that ran out of disk leaves behind, and moving it over the live database would
leave the gateway on an empty database while the restore reports success. Bytes
alone are not identity either: `restore` reads the first 16 bytes of the file
and refuses anything whose header is not the SQLite magic (`SQLite format 3`),
naming the file, so a truncated download or a copy of some other file is
reported as `is not a SQLite database, not restoring` instead of being moved
over the live database while the restore reports success.

The database is not the only state: uploaded media under `data_dir/uploads` is
archived to `<file>.uploads.tar` beside it and restored from the same path by
`restore`, so a dashboard logo does not go missing on a new router. When busybox
`tar` is absent the media is skipped with a message and the database backup still
succeeds. The archive belongs to the database it was written with: a save whose
uploads directory is empty (or whose `tar` is missing) removes a previous
archive rather than leaving it to be restored beside a database that does not
have its media — the `-wal` sibling follows the same rule.

### Scheduled backups

Backups also run themselves, off by default. One copy runs at a time: the cron
job, the LuCI **Backup now** button and a manual `save` all reach the same copy
path, and two interleaved copies on one target write the same file while one
deletes the other's carried `-wal` — a committed transaction dropped from the
backup that reported success. The lock is an atomic `mkdir` in
`/etc/9router-go/backup.lock` that records its holder's pid, so a copy killed
mid-run (a `kill -9`, a reboot during the copy) leaves a stale lock that the
next run steals rather than obeys, and an operator never has to remove a
directory by hand. A lock with no pid recorded yet — the window between the
mkdir and the pid write — is backed off from rather than stolen: it is a
holder that is still starting, not one that died. `restore` obeys the same
lock before it stages or deletes
anything: it is a fourth writer of the live database, and a restore over a copy
in flight takes that copy's `-wal` with it. A `SIGTERM` or `SIGINT` during the
copy ends the run and answers non-zero rather than reporting a saved backup,
and the lock is held until the process is gone: nothing takes the target while
an interrupted copy is still writing it.

```sh
uci set 9router-go.main.backup_schedule='daily'   # off (default) | daily | weekly
uci set 9router-go.main.backup_time='03:30'       # HH:MM; a bad value falls back to 03:30
uci set 9router-go.main.backup_keep='7'           # how many copies to keep
uci commit 9router-go
/etc/init.d/9router-go sync_backup_cron 1         # or just restart; start_service runs it too
/etc/init.d/9router-go sync_backup_cron 0         # drop the entry without touching the schedule
```

On the LuCI page the time is a plain HH:MM field: a value that is not one is
refused instead of stored, because a stored typo would leave the page showing
one time while cron ran another. An empty submission deletes the option — the
runtime reads the absent option as its own `03:30`, so clearing the field and
saving is how the default is asked for again.

The init script owns one cron entry, the same way it owns the health-check one, through the
same `cron_set` path: `sync_backup_cron 1` installs or updates it, `0` removes it, and removal is
the `0` — the mirror of `sync_cron 0` on the health-check side:
it writes `MM HH * * * /usr/bin/9router-go-backup scheduled` (`* * 0` for
weekly), compares before writing, and `prerm` removes it. Each run writes
`/etc/9router-go/backup/data-<YYYYMMDD-HHMM>.sqlite` — stopping the gateway and
carrying the `-wal` and the uploads archive exactly like `save` does — and then
prunes to the newest `backup_keep` copies. `9router-go-backup prune` does the
pruning on its own, and `restore` reads any timestamped copy. The manual
`save <file>` target is never pruned — and a `save` whose target matches the
rotation's stamp shape inside the backup directory is refused outright,
because that name is the scheduled copy's own and the next prune would delete
it.

The schedule is off by default because a router's flash is finite: one database
copy per day is a few hundred kilobytes, which is why `backup_keep` exists. The
count is clamped: a value with more than seven digits, more copies than a box
holds, is treated as the default `7`, exactly like the port and the
`mem_limit`/`nofile_limit` clamps in the service. An unclamped 20-digit option
made busybox arithmetic wrap `total - keep` to a positive number, so the
rotation's early return never fired and every scheduled copy was deleted.

`9router-go-backup` writes its scheduled copies to
`/etc/9router-go/backup/`, which is **not** in the sysupgrade keep list: the
backup is staged in `/tmp`, which is RAM, and up to `backup_keep` database
copies plus the manual save is more than a small router can tar. Copy the
backups off the device before flashing if you want them, and run
`9router-go-backup save` on the new firmware to recreate the default location.

The gateway runs SQLite in WAL mode, so a `data.sqlite-wal` file can sit beside
the database holding transactions that have not been checkpointed into it yet.
`save` copies that file to `<file>-wal` when it exists, and `restore` puts it
back — a copy of `data.sqlite` alone would silently be missing the most recent
writes. In the other direction, `restore` deletes a `-wal`/`-shm` pair belonging
to the database it replaces before writing the incoming file: SQLite replays
whatever `-wal` it finds beside a database, and one from a different database
means corrupted or reverted rows. The `-shm` file is a shared-memory index, never
data, and is never copied.

## Seat attempt budget

```sh
uci set 9router-go.main.seat_attempt_budget_ms='25000'
uci commit 9router-go
/etc/init.d/9router-go restart
```

The gateway's seat retry loop bounds one seat attempt by
`SEAT_ATTEMPT_BUDGET_MS`, read as a positive number of milliseconds
(`basechk/internal/proxy/retry.go`); with the variable unset or non-positive
the loop keeps its own default. On OpenWrt, where there is no `.env` and no
environment file, `seat_attempt_budget_ms` is the only way to set it.

`seat_attempt_budget_ms '0'` — the default — exports nothing and keeps the
gateway's budget. A positive whole number up to 600000 (ten minutes per seat
attempt) is exported as the variable above. An empty or non-numeric value
reads as `0` and exports nothing, and a value above the ceiling is refused
with a log line naming the option rather than exported, which is why the
LuCI page refuses a larger number beside the field — the page and the
service can never disagree.

## Tunnels

- **Cloudflare**: works with no extra package. The gateway downloads
  `cloudflared` into the data directory's `bin/` (`$data_dir/bin`; the
  default is `/opt/9router`) on first enable. Keep the data directory
  writable and reachable; a firmware upgrade that wipes overlay storage
  drops the binary and it is downloaded again on the next start.
- **Tailscale**: install the OpenWrt `tailscale` package
  (`opkg install tailscale`) and bring the daemon up
  (`tailscale up --authkey=...`). The gateway shells out to the `tailscale`
  binary on `PATH`, so nothing else is needed.

## Build

```sh
make ipk                                   # local, relative feed entries
make ipk IPK_BASE_URL=https://...          # index entries point at release assets
IPK_ARCHES='x86_64=linux-amd64' make ipk   # one target only
make ipk-all                               # every release in OPENWRT_VERSIONS
make ipk OPENWRT_VERSION=23.05.6           # one release into dist/ipk/23.05.6/
```

Output: `dist/ipk/<openwrt-arch>/` — or `dist/ipk/<release>/<openwrt-arch>/`
when `OPENWRT_VERSION` is set — each holding both packages plus `Packages` and
`Packages.gz`. `OPENWRT_VERSIONS` defaults to 18.06.9, 19.07.10, 21.02.7,
22.03.7, 23.05.6 and 24.10.8.

Every binary the build downloads is verified against the release's published
`SHA256SUMS.txt` before it is packaged (`make ipk-bins` calls
`scripts/verify-release-checksums.sh` per asset). A truncated download fails
the build instead of shipping a broken binary, and a cached copy left over
from another `VERSION` is refetched once and then fails loudly — the cache is
keyed on the asset name only, so without the check a version bump silently
repackaged the previous release's binary. A local path (`/*`, `dist/*`,
`./*` in `IPK_ARCHES`) is your own build and is not verified.

A daily workflow (`.github/workflows/watch-upstream.yml`) keeps one issue while
this repository is behind on either channel: the newest **stable** upstream
release compared with `version.json`, and the newest **pre-release** compared
with `VERSION`. It never bumps, tags or publishes.

The gateway dispatches `gateway-release` after it publishes a release, and
`.github/workflows/gateway-release.yml` answers with `./scripts/release.sh --yes
<tag>`: the same bump, fragment fold, commit, tag and push a maintainer runs by
hand (a stable bump also moves `version.json`; an experimental bump leaves it
alone). It refuses a dispatch whose tag or channel disagrees, a tag older than
`VERSION`, and a gateway release whose packaged binaries are not both uploaded;
a release that already exists is not rebuilt. Publish by hand from a clean
`main` when a release must not wait for the gateway: `./scripts/release.sh
<version>`. Run the check locally with `bash
scripts/upstream-release-check.sh --dry-run`.

`tools/ipkbuild` writes the `.ipk` tarballs and the index;
`go test ./tools/ipkbuild/` checks the archive layout, the index/file agreement,
the architecture aliasing, the Lua LuCI tree and the absence of CRLF in shipped
scripts.

A CI job (`.github/workflows/openwrt-vm-test.yml`) boots the official 18.06.9
x86-64 image in QEMU on every push and PR to `main`, installs the built
package inside it, and asserts the service starts through procd, answers
`/health`, and the helper scripts run. It is the only suite on a real kernel;
the kiri suite exercises the same procd path inside a container. It also boots
23.05.5, and after the first install it walks the documented lifecycle instead
of stopping at "it started": register the served feed with
`9router-go-feed add http://<host>:<port>`, `opkg update`, reinstall the
package through the feed, and assert opkg then records the version this repo
built, that the probe cron entry stays single, that the generated JWT secret
survives and that the service comes back; then install a second package, built
with a bumped version from the binary the first one shipped, over the first and
assert opkg upgrades it, the runtime copy records the new version, and the
service still answers `/health`; flip `open_lan` on and off and
assert the firewall rule follows; then `opkg remove` and assert no listener,
no cron entry, no rule, and a database left in place.
Three workflows build, and one suite tests the result locally:

| Workflow | Trigger | What it does |
| --- | --- | --- |
| `.github/workflows/build-ipk.yml` | push or PR to `main`, manual | builds every architecture and uploads one artifact per OpenWrt release (`ipk-<release>`, 14 days each) |
| `.github/workflows/gateway-release.yml` | `repository_dispatch: gateway-release` from `luqman-v1/9router-go` (sent after that release's binaries upload) | runs `scripts/release.sh --yes <tag>` (bump, fold fragments, commit, tag, push) and then dispatches `release.yml` on the tag |
| `.github/workflows/release.yml` | push of a `v*` tag | verifies the tag, `VERSION` and `version.json` agree, calls `build-ipk.yml`, and attaches the `.ipk` files plus `Packages.<arch>` and `Packages.<arch>.gz` to the GitHub Release |

Download the artifact for the release you are installing (`ipk-18.06.9`, …)
from a run, unpack it, and install the `.ipk` on a router — or run the kiri
suite below.

## Testing the packages locally with kiri

`scripts/openwrt-kiri-test.sh` boots real OpenWrt userlands as containers
through [kiri](https://github.com/libracoder/kiri). procd is PID 1 inside the
container, so `/etc/init.d/9router-go start` takes the same path it takes on a
router: postinst, the service, the helper scripts and removal are all real.

| Release | Image |
| --- | --- |
| 18.06.9, 19.07.10 | the official `-rootfs.tar.gz`, imported once (these predate the Docker Hub repository) |
| 21.02 and later | `openwrt/rootfs:x86-64-v<release>` |
| 25.12 and later | `SKIP`: these ship apk, not opkg, so an `.ipk` cannot install — only when 25.12+ is passed with `--versions`; the default list stops at 24.10.8 |

```sh
make ipk IPK_ARCHES='x86_64=linux-amd64'
scripts/openwrt-kiri-test.sh                 # 18.06.9 19.07.10 21.02.7 22.03.7 23.05.6 24.10.8
scripts/openwrt-kiri-test.sh --versions "18.06.9 19.07.10 21.02.7 22.03.7 23.05.6 24.10.8 25.12.6"
scripts/openwrt-kiri-test.sh --keep          # leave the containers for a look
```

Each release is asserted for: `opkg install`, the service reporting `running`,
`/health` answering `{"status":"ok"}`, exactly one healthcheck cron line, the
`9router-go-feed status` answer, a forced reinstall that duplicates neither the
cron line nor the listener, the LuCI Lua tree, and `opkg remove` dropping the
init script, the listener and the cron line while keeping the database.

A check that fails prints the failing command's output — its last five lines —
beneath the `  FAIL  <check>` line, so a red run carries the reason: the opkg
output, the logread line, the `/health` answer. The QEMU suite prints the same
captured output for every failed check.

The run ends with a one-line `PASS`/`FAIL` tally for every release and, when a
release failed, a `FAILED: <releases>` line naming them, so a red run's last
lines say which release to look at instead of only "at least one release did
not pass".

Prerequisites: `kiri` on `PATH` with its Docker context (`kiri` is the runtime;
the Docker CLI it ships is used only to import the 18.06 rootfs tarball). The
suite is local only — GitHub's runners have no WSL2 — so CI keeps the QEMU job
(`openwrt-vm-test.yml`) for the 18.06.9 and 23.05.5 images.

To run the QEMU suite locally, install `qemu-system-x86` and a working
Python 3, then:

```sh
make ipk
scripts/python scripts/openwrt-vm-test.py \
  --image openwrt-18.06.9-x86-64-combined-ext4.img \
  --ipk-dir dist/ipk/x86_64 --version "$VERSION"
```

After `make ipk-all` the packages land in `dist/ipk/<release>/x86_64/`, so pass
`--ipk-dir dist/ipk/<release>/x86_64` instead — the command above matches the
output of a plain `make ipk`.

`scripts/python` is the interpreter picker: it runs a Python-3 version gate
(`sys.version_info >= (3, 8)`) on `$PYTHON`, `python3`, `python` and `py` and
uses the first candidate that passes, because on Windows `python3` and
`python` on PATH can be Microsoft Store stubs that exit non-zero without
running anything, and a Python 2 answers a plain `-V` probe yet dies on the
suites' own syntax. When none of the four passes it exits 127 naming them.

Two names pick the gateway release and they are not the same variable:
`VERSION=<release> make ipk` selects the release whose binaries `make ipk-bins`
downloads and the packages name, and `--version` on the VM suite names the
release those packages carry — the two must match the same `v<version>` tag.
`--version` is that gateway release, not this repo's own version. Without a
checkout tag, set the make variable (`VERSION=1.9.18-exp.6 make ipk`); the
workflow reads the `VERSION` file, which carries the same value.

## Versioning

Two files name the gateway release these packages ship, and they mean different
things:

| File | Means | Who reads it |
| --- | --- | --- |
| `VERSION` | the release the packages name, untagged checkout or not | `make ipk-bins` (downloads `v$(VERSION)` assets), the VM suite, the workflow |
| `version.json` | the newest **stable** release on the stable channel | a feed entry, a human checking at a glance |

`make ipk-bins` downloads `https://github.com/luqman-v1/9router-go/releases/download/v$(VERSION)/9router-go-<suffix>`, so a package and a feed entry always name a binary a user can actually fetch — which only holds while the two files are in step. The suffix is a **release asset name**, not a `GOOS/GOARCH` pair; see [RELEASE-ASSETS.md](RELEASE-ASSETS.md) for the fetchable list.

```sh
make version                 # show VERSION, the manifest value, and the tag
./scripts/bump-version.sh 1.9.17          # stable: moves both files
./scripts/bump-version.sh 1.10.0-exp.1   # experimental: moves VERSION only
./scripts/release.sh 1.9.17               # bump + fold fragments + commit + tag + push
./scripts/release.sh --dry-run 1.9.17     # preflight and plan, changes nothing
```

An experimental bump deliberately leaves `version.json` alone: that manifest is
polled on the stable channel, so naming a pre-release there would offer it to
every install. CI enforces the rule — a prerelease `VERSION` must not equal the
manifest value, and a stable `VERSION` must equal it.

## Changelog

Entries are per-PR fragments under `.changes/`, never a hand-edited
`CHANGELOG.md` (see [.changes/README.md](../.changes/README.md)). One file per
PR, named `<pr-number>-<slug>.md`, higher numbers first.

At release time `scripts/release.sh` folds them:

```sh
go run ./cmd/changelog-merge --tag v1.9.11 --dry-run   # preview, writes nothing
make changelog-merge TAG=v1.9.11                       # fold and empty .changes/
```

`CHANGELOG.md` is written by exactly that one step. A `CHANGELOG.md` hunk in a
PR diff is a violation: move the entry into a fragment and revert the hunk. The
reason a shared `## [Unreleased]` section is forbidden is not style — it is the
hottest hunk in any repository, and GitHub's web merge button ignores
`.gitattributes` merge drivers, so two PRs landing in the same window cannot
merge it automatically. A per-PR fragment is a new unique file, so two
concurrent PRs never share a line.

## Notes and limits

- The gateway binary is ~50 MB installed (`Installed-Size` in the package is
  51046 KiB); the `.ipk` itself is ~21 MB compressed, and the dashboard bundle
  embedded in it is 4.6 MB of that. On a 16 MB flash device, install to extroot
  or a USB mount; `data_dir` must be writable and must have room for the
  database.
- No firewall rule is opened automatically. `open_lan` (default `0`) is the only
  way this package writes one, and that rule is LAN input only: it never opens
  the WAN, and it is removed again when the option is turned off or the package
  is uninstalled. Do not forward 20130 from WAN.
- The 32-bit MIPS router families are not built (see Architectures).
- The 32-bit ARM families (`arm_cortex-*`) and 32-bit x86 are not packaged by
  this repository: no 32-bit binary asset exists for `make ipk-bins` (see
  Architectures). Upstream's release page carries native `.ipk` files for those
  names, so the device is installable — just not from this feed or release.
