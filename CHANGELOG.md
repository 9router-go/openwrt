# Changelog

## [v1.9.23-exp.3] - 2027-01-02

### docs(OPENWRT): spell the update-channel binary 9router-go (#717)

- the update-channel section told an operator that auto_update replaces /opt/9router/bin/9router.go — a file the package never installs; the runtime copy is 9router-go in the launcher and postinst, and the sentence now names it.

### docs(OPENWRT): reunite each option section with its own prose (#716)

- several option sections carried another option's prose after an earlier shuffle: the Azure heading sat over the Antigravity pair text, Desktop app paths over the jailbreak text, GitHub token over the CodeBuddy text, the first Kiro heading over the loopback-URL and seven-OAuth-pairs texts, and Extra CA bundle over the ZCode-plan text; each block now lives under the heading that names it.
- the Jailbreak block lost its uci commit/restart lines and fence to the same shuffle; restored, and the duplicate ## Kiro heading is gone with its body reunited under the section's own block.

### docs(OPENWRT): name the Tunnels cloudflared location $data_dir/bin (#715)

- the Tunnels section stated the cloudflared download location as the hardcoded default /opt/9router/bin/ while the launcher, postinst and prerm all resolve $data_dir/bin; the sentence now names the data directory's bin/ with the default spelled once, and "Keep /opt writable" follows the data_dir the box actually uses.

## [v1.9.23-exp.2] - 2026-12-31

### chore(ci): bound release.yml's verify and publish jobs like every other workflow (#714)

- release.yml's verify and publish jobs named no timeout-minutes, so a hung publish burned runner time up to GitHub's 360-minute default; verify is bounded at 10, publish at 20, matching the sibling workflows' budgets.
- Harness case 9p lints release.yml: every runs-on job must name timeout-minutes (the reusable-workflow call job is exempt — the schema refuses the key there) and pins the two bounds.

## [v1.9.23-exp.1] - 2026-12-29

### chore(docs): add the gateway-release workflow row to the README table (#713)

- The README's "What is here" table omitted `.github/workflows/gateway-release.yml`, the workflow that cuts every release tag the gateway dispatches; the table now names the dispatch trigger and the replayed `./scripts/release.sh` path.
- New harness case 9q greps the README for every `.yml` under `.github/workflows` so the table cannot fall behind the workflow directory again.

### chore(docs): name all six kiri releases in the AGENTS.md command comment (#712)

- AGENTS.md's kiri command comment named four releases while `scripts/openwrt-kiri-test.sh` boots six; the comment now names the same six releases the script's `VERSIONS` default carries.
- New harness case 9p greps the comment against the script's `VERSIONS` default so the two cannot drift apart again.

### fix(backup): refuse a manual save into the rotation under a stamp-shaped name (#711)

- `9router-go-backup save` now refuses a target matching `$BACKUP_DIR/$SCHEDULED_STAMP` with a message naming the collision, so an operator's manual copy under a `data-<YYYYMMDD-HHMM>.sqlite` name is no longer written into the rotation's own glob and deleted by the next scheduled prune.
- New harness case 8m asserts the refusal and that the default manual save still works; docs/OPENWRT.md's "never pruned" sentence names the refusal.

### fix(wrapper): remove the pid file a failed exec leaves behind (#710)

- A failed exec — a truncated or wrong-architecture runtime copy, the failure postinst's own gate catches — left the pid file naming a process that never became the gateway, and every liveness reader answered `kill -0` on it as running. The launcher now sets an EXIT trap after the pid-file write that removes the file only while it still names this pid; a successful exec replaces the shell and the trap never fires.
- The harness case 25 exec stub now execs the selected binary instead of `exit 0` (a real exec replaces the shell, so the trap dies with it), and new case 25c runs the real wrapper under a shell probe — busybox, `sh`, then `dash`, first one that runs EXIT traps on a failed exec — with a guard pinning that a successful exec keeps the pid file.

### fix(luci): re-read the state after a start, not the truncate window (#709)

- The LuCI controller no longer answers a start or restart from a single pid-file read: the init truncates the pid file before procd spawns and the launcher writes the new pid only after exec, so the first read landed in the truncate window and every Start answered `running:false, pid:null`. The state is re-read in a bounded loop (up to 5 x `sleep 1`) until the launcher's pid shows up; a refused start and a stop keep the immediate answer.
- The controller stub learned `LUCI_STUB_PID_EMPTY_FIRST` (first n pid-file reads answer empty) and new case 5f drives the real shipped controller text through it, plus a guard pinning that a stop does not wait.

### fix(backup): strip a trailing slash from data_dir like postinst does (#708)

- `9router-go-backup` now runs the same length-guarded trailing-slash strip loop postinst carries before it builds the db and uploads paths, so `option data_dir '/opt/9router/'` no longer yields `<dir>//db/data.sqlite` and `<dir>//uploads` paths that disagree with the stripped keep pair postinst records.
- New harness case 8l runs the retargeted helper against a trailing-slash `data_dir` both with and without the database present and asserts no doubled slash reaches the refusal, WAL, or media-archive lines.

## [v1.9.22] - 2026-12-28

### The docs describe the launcher's real Python-3 probe

- `docs/OPENWRT.md` and `README.md` said `scripts/python` runs `-V` on each candidate; the launcher actually runs a Python-3 version gate (`sys.version_info >= (3, 8)`), so a Python 2 that answers `-V` is refused and a Microsoft Store stub is skipped. Both paragraphs now describe the gate and the exit-127 answer.
- The shell harness ratchets both files: each must carry the version-gate wording and no longer claim the launcher "runs `-V`".

## [v1.9.20-exp.8] - 2026-12-19

### Zcode client-identity overrides reach the service

- `zcode_identity_app_version`, `_platform`, `_release_channel`, `_language`, `_timezone`, `_os_version` export `ZCODE_IDENTITY_APP_VERSION` / `_PLATFORM` / `_RELEASE_CHANNEL` / `_LANGUAGE` / `_TIMEZONE` / `_OS_VERSION` for one line of at most 128 bytes of letters, digits, `.`, `:`, `/`, `_` and `-`, with leading and trailing blanks trimmed; `zcode_identity_session_seed` exports `ZCODE_SESSION_SEED` with the 256-byte bound the seed's role as the session-id HMAC key deserves
- Empty — the packaged default — exports nothing for all seven, so the gateway keeps its own defaults (`unknown`, the runtime's own `GOOS-GOARCH`, `production`, `en`, `UTC`, `unknown`, `9router-zcode`); a refused value exports nothing and is logged naming the option
- The LuCI page carries the same rules as `o.validate`, and the seed is a password field whose untouched Save keeps the stored value, because replacing it changes every session id the gateway derives; docs/OPENWRT.md names each variable, its gateway fallback and the refusal behaviour

## [v1.9.20-exp.7] - 2026-12-19

### UPDATE_REPO / UPDATE_URL / UPSTREAM_API_BASE as UCI options

The gateway's updater reads its channel from `UPDATE_URL`, `UPDATE_REPO` and
`UPSTREAM_API_BASE` (`internal/updater/updater.go`), each with its own built-in
default. OpenWrt had no way to set any of the three — the init script exported
none, the UCI defaults carried no option and the LuCI page had no field — so a
fork's manifest, a fork's repo, or a mirror in front of `api.github.com` was
unreachable on a box with no `.env`.

`update_repo`, `update_url` and `upstream_api_base` now ship in
`9router-go.config`, default empty, and `9router-go.init` exports each only
when set so the gateway's own channel stands while they are empty. The guards
follow the shape each value needs: `update_repo` is the `owner/repo` slug the
GitHub Releases URL is built from, so only the bytes a slug carries and at most
128 of them are exported; `update_url` and `upstream_api_base` are URLs that
carry a path behind their host, so both are exported only as an `http(s)` value
up to 512 bytes. A refused value is logged naming the option and never aborts
the start.

The LuCI page carries the three fields with the export's own rule as each
field's validate, and `docs/OPENWRT.md` documents the guard and the caveat that
with `auto_update='0'` (the default) opkg owns the version and these settings
change nothing the package installs.

### Upstream proxy settings for providers behind a parent proxy

- `upstream_proxy` is exported as `HTTP_PROXY`, `HTTPS_PROXY` and
  `ALL_PROXY`, and `upstream_no_proxy` as `NO_PROXY`, so a box that can only
  reach its providers through a parent proxy, a tunnel or an
  HTTPS-inspecting image can name it — OpenWrt has no `.env` and no
  environment file, and the init script exported none of the four variables
  before. Empty (the default) routes nothing through a proxy and the
  gateway dials providers directly.
- The proxy is exported only as `http://`, `https://` or `socks5://` URL up
  to 512 bytes, and the bypass list is bounded at 512 bytes; a refused value
  is logged naming the option instead of reaching the gateway's transport as
  a proxy it cannot dial. The LuCI page carries the same rules.
- The shell harness asserts the exports, the refusals and the bounds for
  both options.

### Output-mode flags as UCI options

- Add `output_rtk` (default 1), `output_caveman`, `output_ponytail` and `output_adhd` (default 0) to `openwrt/9router-go.config`, each exported by the init script as `RTK_ENABLED` / `CAVEMAN_ENABLED` / `PONYTAIL_ENABLED` / `ADHD_ENABLED`. On OpenWrt, where there is no `.env`, the env exports are the only way to set the four modes `internal/app/params.go` reads.
- `RTK_ENABLED` is a tripwire (`!= "false"`), so `output_rtk 0` exports the exact `RTK_ENABLED=false` and `1` exports `RTK_ENABLED=true`; the other three are enabled only by the exact `"true"`, so `1` exports the flag and the packaged `0` exports nothing — absent is off.
- LuCI gains four `Flag` fields and `docs/OPENWRT.md` an "Output modes" section; the harness asserts each option's `1`, `0` and non-boolean spellings through a `procd_set_param` recorder.

## [v1.9.20-exp.3] - 2026-12-18

### The reload trigger watches the UCI file, not a bare name

- `service_triggers()` passes `/etc/config/$NAME` to `procd_add_reload_trigger`, so `uci commit 9router-go` followed by `reload_config` — what LuCI's Save & Apply runs — reloads the gateway as the init's comment already promised. The bare `9router-go` argument registered a trigger for a file procd never observes, leaving a port change to wait for a manual restart.
- The shell harness's reload-trigger case asserts the recorded argument is the absolute UCI file path.

### Backup

- `9router-go-backup save` refuses a second argument with the usage line and exit 1 instead of silently dropping it while writing to the first.

### The watchdog restarts a wedged gateway on an image without logger

- The healthcheck guards its `logger -t` calls (`command -v logger` beside a no-op fallback), so an image whose busybox userland has no logger keeps counting failed probes and restarts the gateway at the threshold instead of dying with exit 127 at the first log line, with the wedge invisible; images that have logger log exactly as before.

### Configuration

- The LuCI page now refuses a `healthcheck_backoff` above 999999 with an error beside the field, instead of storing a value the watchdog then reads as 0: `9router-go-healthcheck` rewrites anything wider than six digits back to 0, so the page only stores backoffs the quiet window actually honours. 0 stays valid — it is the documented default (probe from the next minute).

### Backup

- `9router-go-backup restore` now reads the first 16 bytes of the incoming file and refuses anything whose header is not the SQLite magic, naming the file, so a truncated download or a copy of some other file is no longer moved over the live database while the restore reports success.

### The boolean options read as exact 0 or 1, not as octal

- openwrt/9router-go.init's seven boolean guards (`enabled`, `auto_update`, `healthcheck`, `open_lan`, `trust_proxy`, `trust_cloudflare`, `auth_cookie_secure`) passed the zero-padded spellings through a character case and then read them in `[ ... -eq 1 ]` tests, so `option enabled '00'` stopped a service whose default is on and `option open_lan '01'` turned the LAN rule on; each guard now matches only the exact spellings and every other value takes the option's own default, matching the healthcheck's exact-string compares and postinst's exact-`0` off mapping
- Four harness cases pin the zero-padded spellings through start_service (enabled, healthcheck, open_lan, trust_proxy), and the docs' Service-control boolean paragraph states the exact-spelling rule

### init

- `log_level` now exports only debug/info/warn/error, the levels the LuCI page offers; any other hand-edited value exports nothing and logs `log_level '<value>' is not a level the gateway has, exporting nothing` instead of reaching the gateway verbatim.

### Configuration

- The log file option now says what a relative value does: the init script refuses any `log_file` that does not begin with `/`, logs the refusal, and keeps the gateway on stdout only, and docs/OPENWRT.md names that rule beside the /tmp preference instead of leaving an operator with no file and no stated reason.

### Configuration

- Add the `onboard_max_attempts` and `onboard_retry_delay_ms` UCI options, both default `0`: the init script exports `ONBOARD_MAX_ATTEMPTS` and `ONBOARD_RETRY_DELAY_MS` only as a positive whole number within a length bound (four digits / seven digits), so the project-onboarding retries the gateway reads from its environment now have a UCI surface (with LuCI fields and docs) where there is no `.env` and no environment file.

## [v1.9.20-exp.2] - 2026-12-17

### Configuration

- The JWT secret and the two generated secrets now have exactly two install-time generators, `sha256sum` and `md5sum`: postinst no longer falls back to `base64`, which is not an 18.06 default applet, so an image with neither hasher logs `could not generate ...` per option and leaves the options empty for a later install to fill in, instead of pretending a generator exists.

### The pid-file paragraph stops quoting a builtin

- docs/OPENWRT.md's pid-file paragraph said the launcher writes `/var/run/9router-go.pid` with `echo $$` before `exec`, but openwrt/9router-go.wrapper writes it with `printf '%s\n' "$$"`; the paragraph now names the write without pinning a builtin ("written by the launcher before it exec's the binary") and keeps its `procd_set_param pidfile` contrast
- A docs-gate harness case pins the paragraph: it must keep naming the launcher as the writer and must not quote `echo $$`

### Configuration

- Add the `qoder_model_queue_max_wait_ms` UCI option: `QODER_MODEL_QUEUE_MAX_WAIT_MS` is exported only for a positive whole number of milliseconds — 0, empty and non-numeric keep the gateway's own model-queue bound, and a value past seven digits is refused — with a LuCI field and docs, so an operator can bound how long a Qoder request waits for a free model slot.

### Export PPROF_ENABLED for the profiling endpoint

The gateway registers `/debug/pprof` only when `PPROF_ENABLED` reads
`"true"` (`basechk/internal/handlers/router.go`, `EqualFold`), and no
shipped script exported it, so the profiling endpoint was unreachable from
OpenWrt no matter what the operator set. The new `pprof` UCI option (`'0'`
default) is read with the shared boolean guard: `'1'` exports
`PPROF_ENABLED=true`, and `'0'` — the default — exports nothing and leaves
the endpoint unregistered, because the profiles it hands out are readable
by anyone who can reach the gateway. The LuCI page carries the same flag
with a localhost warning, and the docs name the Profiling section beside
the Configuration block.

### Documentation

- Document `healthcheck_timeout`'s 60-second ceiling beside the existing 0-floor note: the healthcheck clamps any value above 60 to the cron interval, so a long timeout can never block the scheduled backup behind the probe in crond's one-at-a-time queue — with the same bound in the option's comment in `openwrt/9router-go.config`.

### Export SEAT_ATTEMPT_BUDGET_MS as a UCI option

The gateway's seat retry loop reads a positive number of milliseconds from
`SEAT_ATTEMPT_BUDGET_MS`
(`basechk/internal/proxy/retry.go`, default 0), and no shipped script
exported it, so the setting had no way to reach the gateway from a router.
The new `seat_attempt_budget_ms` UCI option (`'0'` default) is read with the
shared numeric guard and a length bound before the range test: a positive
value up to 600000 (ten minutes per seat attempt) is exported, `0` and every
refused value export nothing, and an over-ceiling value is refused with a
log line naming the option. The LuCI field range-validates the same ceiling,
so the page and the service can never disagree, and the docs name the
contract beside the option.

### The docs say what log_level does with an unknown value

- The `log_level` row in docs/OPENWRT.md names the four spellings the LuCI page and the gateway have (debug, info, warn, error) and states that anything else exports nothing, mirroring the `log_format` row beside it. A harness docs-gate case pins the row's text.

### Configuration

- State the `healthcheck_backoff` magnitude bound wherever the option is documented: a value wider than six digits is read as `0` (the default), the same clamp shape the threshold and timeout rows describe. The script already clamped the value; the Service-control row, the backoff paragraph and the `9router-go.config` comment named only the non-numeric refusal, and harness cases now pin all three.

### Configuration

- Add the `extra_ca_certs` UCI option: `NODE_EXTRA_CA_CERTS` is exported only when set and only as an absolute path under the configured `data_dir` or `/etc` (256-byte bound), so an image whose upstreams use a private CA can name the extra CA bundle the gateway loads beside the system roots — with a LuCI field and docs — where there is no `.env` and no environment file.

### Router master key: the retired key is a UCI option

- `router_master_key_previous` (default empty) exports `ROUTER_MASTER_KEY_PREVIOUS` only for a base64 32-byte key (44 characters of the base64 alphabet plus one trailing `=` pad); a wrong length, a missing or mid-string pad, a byte outside the alphabet or whitespace is refused with a log line naming the option
- Empty exports nothing: a rotation stays one-way until the operator restores the old value, and moving the new key back into `ROUTER_MASTER_KEY` with the old one here is the whole rollback
- The LuCI page carries the masked, read-only field and docs/OPENWRT.md ("Router master key") names the revert path; the rotate-then-clear sequence is a CLI one

### Config

- Add the opencode executor's two stealth switches as UCI options: `opencode_plain_http` and `opencode_v2_reference_fingerprint`, both default `0`. Each is exported to the service only when it reads `1` (`OPENCODE_PLAIN_HTTP=1` / `OPENCODE_V2_REFERENCE_FINGERPRINT=1`), matching the gateway's exact-`"1"` comparison, and every other spelling exports nothing. Covered by LuCI Flag fields, docs/OPENWRT.md rows, and a shell-harness case asserting both the `1` export and the six non-`1` spellings that stay unset.

### ZCode plan reachable from UCI and LuCI

- `zcode_oauth_origin` and `zcode_plan_jwt` (both default `''`) export `ZCODE_OAUTH_ORIGIN` and `ZCODE_PLAN_JWT` — the base the device-code OAuth flow calls and the bearer token the plan executor sends — only when set: the origin for an http(s) origin (scheme, host charset, no path, no whitespace), the JWT for a value up to 256 bytes. Empty exports nothing, so a fresh box keeps the gateway's own origin and the dashboard connections, and a refused value is logged naming the option instead of reaching the gateway
- The LuCI page carries an origin field with the same guard plus a secret field for the token, and docs/OPENWRT.md names each export, the rule and the empty default

### Export FORCE_FALLBACK_ON_ALL_UNAVAILABLE for the force-fallback switch

The gateway answers the fallback message only when
`FORCE_FALLBACK_ON_ALL_UNAVAILABLE` reads `"true"`
(`basechk/internal/handlers/chat/force_fallback.go`, `EqualFold`), and no
shipped script exported it, so the setting had no way to reach the gateway
from a router. The new `force_fallback` UCI option (`'0'` default) is read
with the shared boolean guard: `'1'` exports
`FORCE_FALLBACK_ON_ALL_UNAVAILABLE=true`, `'0'` exports `false`, and a value
outside the boolean set reads as the default. The LuCI page carries the same
flag, and the docs name the exact spelling the gateway compares against.

### Configuration

- Add the `no_install_ca` UCI option (default `0`), exported as `NO_INSTALL_CA=1` only when the option is exactly `1`, so the gateway skips installing its MITM root CA into the system trust store — a step that cannot succeed on a router, which has neither `/usr/local/share/ca-certificates` nor `sudo`. The gateway still generates and saves the CA; only the system-wide trust step is skipped, and every other spelling of the option exports nothing.

### Configuration

- Add the `minimax_headers_timeout_ms` UCI option (milliseconds, `0` = the gateway's own bound): a positive whole number is exported as `MINIMAX_CODE_RESPONSE_HEADERS_TIMEOUT_MS`, raising the response-header wait for the two MiniMax Code regions alone instead of weakening it for every provider, with a LuCI field and docs (Closes #422).

### Harness

- Assert that the installed health-check cron entry actually executes: the VM suite stages `/var/run/9router-go-healthcheck.failures`, waits one cron interval and requires the marker gone, so an entry that installs, counts right and fires nothing no longer reports a green pass on either CI image.

### Desktop app paths reach the service

- `minimax_desktop_data_dir` exports `MINIMAX_DESKTOP_DATA_DIR` and `autoclaw_snapshot` exports `AUTOCLAW_SNAPSHOT`, each only when set: empty — the packaged default — exports nothing and the gateway keeps its own defaults (the default desktop install location, and the collector's own snapshot path)
- Both are paths the gateway resolves on its own, so only an absolute value up to 256 bytes is exported; a relative one (read against the process's working directory) or a longer one exports nothing and leaves a log line naming the option
- The LuCI page carries the two fields with the same rule, so a spelling the service drops is refused beside the field instead of stored, and docs/OPENWRT.md names each variable, its gateway fallback and the refusal behaviour

### The VM suite proves the dashboard answers on the LAN address

- The QEMU walkthrough moves the guest's LAN onto the slirp subnet so
  packages can be served, then probed the gateway only on loopback, so
  the bind host, the port and the LAN firewall rule were each asserted
  in isolation and never together: a service that answered only on
  `127.0.0.1` left the dashboard unreachable where an operator's
  browser sits with every check on both images green. The new check
  fetches `/health` over the guest's own LAN address from inside the
  guest and asserts the status body, and a hardcoded loopback `HOST`
  export in `start_service` makes it fail naming the refused
  connection.

### A GitHub token is settable as a UCI option, to leave the anonymous api.github.com quota

The jailbreak importer and the dashboard's skills search both read
`GITHUB_TOKEN` from the environment (each with a `TrimSpace` around the
variable) to leave the anonymous 60-requests-per-hour `api.github.com` quota,
and on OpenWrt there is no `.env` file, so a router could not set it: a box
that followed several jailbreak collections, or ran a skills search, exhausted
the anonymous quota and every source after that answered `403` with nothing
the operator could change.

The package now carries the `github_token` option, exported as `GITHUB_TOKEN`
only when it is set: empty (the default) exports nothing and every call stays
anonymous rather than raising an empty variable whose operator reads the quota
as raised. The bound is the token alphabet plus a length — letters, digits,
`.`, `_` and `-` up to 256 bytes, far above every token GitHub issues — and a
value outside it is refused and logged naming the option, because a token
carrying a stray byte fails with `401` on every call. The LuCI page carries the
option as a password field with the same empty-submission guard the generated
secrets use.

### The Kiro executor's two settings are UCI options

- Added `kiro_create_response` and `kiro_integrity_gate` to
  `openwrt/9router-go.config`, exported by `openwrt/9router-go.init` only when
  set: `KIRO_CREATE_RESPONSE` for the mode words `auto`/`always`/`off`, and
  `KIRO_INTEGRITY_GATE` for the executor's own off words
  `off`/`0`/`false`/`no`/`disabled`. On OpenWrt these two variables previously
  had no surface at all — the executor reads
  `NINEROUTER_KIRO_CREATE_RESPONSE` then `KIRO_CREATE_RESPONSE` and maps every
  other spelling back to its default `auto`, and keeps the integrity gate on
  unless it names one of those off words — so an operator had no way to name
  either. A spelling outside the exported set is refused rather than exported
  as a variable that looks chosen and means a default.
- The LuCI page carries a list of exactly the exported spellings, and
  `docs/OPENWRT.md` documents both variables in a `## Kiro` section.
- The shell harness drives `start_service` with each option and asserts the
  empty, every enumerated and the refused spellings across both variables.

### Added

- `injection_guard` UCI option (`1` default): the only export of
  `INJECTION_GUARD_DISABLED=true` happens on `0`; every other spelling exports
  nothing and the gateway's prompt-injection guard stays armed.
- LuCI flag and the `## Prompt injection guard` docs section naming the
  inversion and the fail-open it controls.
- Harness case pinning the export and its absence for `1`, empty, `off` and
  a trailing-space `0 `.

### GitHub Copilot profile: two overrides reachable from UCI and LuCI

- `github_copilot_cli_version` and `github_copilot_machine_id` (both default `''`) export `GITHUB_COPILOT_CLI_VERSION` and `GITHUB_COPILOT_MACHINE_ID` — the `copilot/<version>` user agent and the `x-client-machine-id` device id the gateway sends toward the Copilot endpoints — only for a version token (leading letter or digit, then letters, digits, `.`, `_` or `-`, up to 32 characters) and a UUID (36 characters in the 8-4-4-4-12 groups); empty or a refused value exports nothing and is logged
- The LuCI page carries both fields with the same guard, and docs/OPENWRT.md ("GitHub Copilot profile") names the gateway reads, both guards and the refused-value log line

### Configuration

- Add the `jailbreak_import_allow_private` UCI option (default `0`), exported as `JAILBREAK_IMPORT_ALLOW_PRIVATE=1` only when the option is exactly `1`, so a jailbreak repository hosted inside the router's own networks can be imported; every other value exports nothing and the gateway's private-network refusal stands.

### Added

- UCI option `router_master_key`, filled once by postinst with the base64 of 32 random bytes; the service exports it as `ROUTER_MASTER_KEY` only in that shape (44 base64 characters decoding to 32 bytes), and the LuCI page carries it as a masked read-only secret field.

### The seven provider OAuth app pairs are UCI options

- Added fourteen options — `codex_`, `github_`, `gemini_cli_`, `xai_`,
  `qoder_`, `qoder_cn_` and `qoder_team_` `oauth_client_id` /
  `oauth_client_secret` — exported by the init script as
  `<PROVIDER>_OAUTH_CLIENT_ID` / `<PROVIDER>_OAUTH_CLIENT_SECRET` only when
  set, bounded at 256 bytes, with the matching LuCI fields and
  docs/OPENWRT.md rows.
- The gateway reads those variables with `os.Getenv`
  (`internal/providers/oauth.go`) and keeps its packaged app while they are
  absent, so empty (the default) exports nothing; qoder, qoder-cn and
  qoder-team ship no app at all, so the options are the only place an app
  for them can be named.
- The shell harness asserts each pair: a set value reaches procd, the empty
  default exports nothing, and a value past 256 bytes is refused whole.

### Configuration

- Add the `agy_path`, `agy_acp_data_dir` and `agy_acp_pool` UCI options: `AGY_PATH` and `AGY_ACP_DATA_DIR` are exported only when set and only as absolute paths, and `AGY_ACP_POOL=false` only when the option is `0`, so the ACP settings the gateway reads from the environment now have a UCI surface (with LuCI fields and docs) where there is no `.env` and no environment file.

### A backup no longer leaves the gateway down when the pid file is empty

`9router-go-backup` decided whether to restart the gateway after the copy from
the pid file alone, and the window `start_service` leaves - the init truncates
the file before procd spawns, the launcher writes the new pid only after exec -
made that read "not running": the save stopped the gateway for the copy and
reported success without ever starting it again. Liveness now falls back to
`/etc/init.d/9router-go status`, the verdict the healthcheck's stop-gate already
reads, and only a clear `running` counts, so a gateway the operator stopped is
still never restarted by a backup.

### fix(backup): exit non-zero on a signalled copy and keep the lock

- `take_lock` installed one handler for EXIT, INT and TERM
  (`trap 'rm -rf "$lock"' EXIT INT TERM`). The handler removed the lock without
  exiting, so a TERM during the copy released the lock while the copy was still
  writing and the helper then printed `saved ...` and exited 0: a cron run or the
  LuCI **Backup now** button starting in that window took the same target with
  two writers, the corruption the lock exists to prevent, and the operator was
  told the interrupted copy had succeeded. `trap 'exit 1' INT TERM` now ends the
  run with the removal kept on `trap 'rm -rf "$lock"' EXIT`, which an `exit` from
  a trap still runs, so the lock is held until the process is gone and released
  once it is.
- Harness: the backup group starts the helper in the background against a
  lingering `cp` stub, sends SIGTERM mid-copy and asserts the lock is still held
  while the copy finishes, that the run answers non-zero with no `saved` line on
  stdout, and that the lock is released once the process is gone.

### Added

- Six OAuth app override options for the CodeBuddy (CN and INTL) and Cline
  token exchanges: `codebuddy_cn_oauth_client_id` /
  `codebuddy_cn_oauth_client_secret`, `codebuddy_intl_oauth_client_id` /
  `codebuddy_intl_oauth_client_secret`, `cline_oauth_client_id` /
  `cline_oauth_client_secret`. Each is exported verbatim only when set, up to
  256 bytes; a longer value exports nothing and is logged. Empty (the default)
  exports nothing and the gateway keeps the app it ships with. The options and
  the export rules are documented in `docs/OPENWRT.md`, and the LuCI page
  carries the same fields.

### Harness

- Assert the init script's `service_triggers` registers a procd reload trigger for `9router-go`, so deleting the call no longer ships green (a UCI change would then need a manual restart).

### test(kiri): name the release that failed in the run summary

- The kiri suite's closing line said only `FAILED: at least one release did
  not pass`, so with six releases in the default list the reader could not tell
  which one failed without scrolling the whole log, while the shell harness and
  the VM suite both name their failures.
- `scripts/openwrt-kiri-test.sh` now accumulates the failing release names and
  prints them after the colon (`FAILED: 19.07.10`), and ends every run with a
  one-line `PASS`/`FAIL` tally for each release in the order `--versions`
  named them.
- A shell-harness case (`the kiri summary names the release that failed`)
  drives the suite against a stub `kiri` that runs a green release and a red
  one, so the summary must name the failing release, tally both, and exit 1.

### test(harness): cover detect_arch's total failure

- The opkg stub's `print-architecture` answer is now `OPKG_ARCH_OUT`, defaulting to the previous bytes, so a case can name a box whose opkg reports only `all`/`noarch` or nothing.
- "the opkg fallback skips the all and noarch entries" pins the awk filter's skip and the real-arch answer.
- "no arch from either source refuses and writes nothing" reaches `detect_arch`'s `return 1` and `do_add`'s "cannot determine the OpenWrt architecture." refusal, which the constant stub answer made unreachable.

### test(ipkbuild): assert no @VERSION@ placeholder survives in data.tar.gz

- `withVersion` substitutes `@VERSION@` only in the control archive (deliberately
  control-only), and `TestVersionPlaceholderIsSubstitutedInEveryControlMember`
  pinned that half — but nothing read `data.tar.gz` back, so a data member that
  names the placeholder (a new helper script, a LuCI template) shipped the
  literal token and the leak AGENTS.md §7's landmine table names survived every
  suite. The test now untars `members[2]["data.tar.gz"]` of both packages and
  fails on any member still carrying the placeholder, so the shipped tree passes
  and the day a data script wants the version the run fails naming the member.
- No production change: the shipped tree names the placeholder in
  `openwrt/postinst` only, a control member.

### Test ratchets final newlines under luci-app-9router-go

- `TestTextFilesEndWithOneNewline` enumerated `openwrt/` with `os.ReadDir`
  and skipped directories, so nothing under `luci-app-9router-go/` was
  ratcheted: `postrm` ended `exit 0` with no final newline, where the next
  appended line lands as `exit 0rm -f ...` and the removal side stops
  clearing the LuCI caches. The test now walks the whole tree with
  `filepath.WalkDir`, and `postrm` carries the missing newline
  (Closes #560)

### The harness pins `9router-go-feed add`'s `FEED_BASE` path

- Every feed case passed the URL as an argument, so `do_add`'s `base="${1:-$FEED_BASE}"` was driven by nothing: an env-only registration could regress to a doubled slash, to an unrefused schemeless URL, or to preferring the environment over the argument the operator typed, with the whole suite green
- Three cases beside the existing feed cases now cover the form the helper's own header advertises: `FEED_BASE` with a trailing slash registers one slash, a schemeless `FEED_BASE` is refused with the conf byte-identical, and an argument overrides `FEED_BASE` (Closes #557)

### test(ipkbuild): fail when a packaging asset is missing from the manifest

- `loadAssets`' file list is hand-maintained: a file added under `openwrt/`
  that nobody adds to `files` shipped in no package — the build installed
  without it and no test, doc or message said so. `TestIpkArchiveLayout` and
  `TestIpkMemberModes` read only the members the list already produces.
- `TestEveryFileInThePackagingTreeIsPacked` walks `openwrt/` and fails when a
  regular file maps to no dest in that list. `control.in` is named shipped (the
  control template, read before the list); `notShipped` holds the deliberate
  exceptions once, each with its reason — the tree has none today.
- The walk's bite is permanent in-test: dropping a
  `luci-app-9router-go/README.md` into a copy of the tree must be reported as
  unpacked (Closes #559)

### fix(wrapper): silence uci's error on a box with no config

- The launcher reads `data_dir` as `uci -q get 9router-go.main.data_dir 2>/dev/null`, matching every other script in the package, so a box with no `/etc/config/9router-go` no longer prints uci's "Entry not found" to stderr on every CLI call or into logd as a service error

### release.sh counts fragments the way the changelog reader folds them

- `has_pending_fragments` used to plan a fold for any non-README name under `.changes/*.md`, including a directory or an unreadable file, while `internal/changelogfrag` folds only regular, readable, non-empty fragments — so a stray `.changes/<name>.md` directory ran `make changelog-merge`, which answered "no fragments to merge" and exited 1 after bump-version.sh had already rewritten VERSION and version.json
- The presence test now counts only a readable fragment with a non-blank body, and a `check_fragments` preflight refuses a `.changes/` entry no reader can fold, naming the entry before anything is bumped

### The release watcher checks the asset's machine, not only its ELF class

`assets_ok()` read five bytes of each release asset and verified the ELF
magic and `EI_CLASS=2`, so a release whose published binary is a 64-bit ELF
for the wrong machine passed the watcher and the tracker opened for a
version `make ipk-bins` cannot fetch. The check now range-reads the 20-byte
ELF header and compares `e_machine` beside the class (62 for
`linux-amd64`, 183 for `linux-arm64`), deferring the channel as "assets
pending" and naming the asset and machine when they disagree.

### test(harness): cover `9router-go-backup list`, the one verb with no case

- The shell harness drove save, scheduled, prune and restore but never `list`, so a regression that broke the verb an operator reaches for first — a missing `BACKUP_DIR` guard, an `ls` failure under `set -e`, or the verb dropped from the dispatch — shipped with every case green.
- Two cases beside the backup block: `list` on a state with no backup directory prints its no-backups line, writes nothing to stderr and exits 0; `list` after a save names the file the copy wrote.

### test(ci): fail when a PR diff touches CHANGELOG.md

- AGENTS.md §5.B and §7 call a `CHANGELOG.md` hunk in a PR "a violation,
  not a nit" and name the machine-checkable rule
  (`git diff --name-only | grep -x CHANGELOG.md`), but no workflow ran it:
  the one hunk the `.changes/` fragments exist to prevent was re-created by
  concurrent PRs while gofmt, vet and the test suite stayed green.
- The build-ipk.yml test job carries a step that, on `pull_request` only,
  diffs the base ref by name and fails naming the file, the
  `.changes/<pr-number>-<slug>.md` fragment path to use instead and the
  revert command.
- A Go test in `tools/ipkbuild` pins the gate: it walks the test job's steps
  and requires one naming both `CHANGELOG.md` and `.changes/` with an `if:`
  restricted to `github.event_name == 'pull_request'`.

### fix(kiri): a failed check prints the command's output

- `check_cmd` in `scripts/openwrt-kiri-test.sh` captured nothing: it ran
  `"$@" >/dev/null 2>&1` and printed only `  FAIL  <desc>`, so a red run
  reported its failures with no opkg output, no logread line and no `/health`
  answer beside them. It now captures the output and prints its last five
  lines beneath the FAIL line, matching what the QEMU suite already prints
  for every failed check.
- The per-check non-fatal behaviour, the per-release rollup and the
  exit-1-on-FAILED contract are unchanged.
- A shell-harness case (`a failed kiri check prints the command's output`)
  drives the suite against a stub `kiri` that fails one check with a named
  reason and asserts the reason reaches the run's output.
- `docs/OPENWRT.md`'s kiri section states the new report shape.

### `make -n ipk` hands ipkbuild the right-hand side the shell reads

`IPK_ARCH_ARGS` split an `IPK_ARCHES` entry with
`$(word 2,$(subst =, ,…))`, which answers with the segment between an entry's
first and second `=`, so the two readers of one entry disagreed: with
`IPK_ARCHES='x86_64=dist=a/b'` the dry run handed ipkbuild
`-arch x86_64=dist/ipk-bin/dist` while `ipk-bins` — which cuts at the first
`=` — read the operator's whole value and refused it. The right-hand side is
now cut at the first `=` wherever `IPK_ARCH_ARGS` reads it, an `=`-carrying or
path-shaped suffix is handed on whole, and
`TestIpkArchArgsReadsTheSameRightHandSideTheShellReads` pins the `-arch` value
for both shapes beside the asset-suffix rewrite the default build uses.

### postinst warns about a missing cron on the install path too

`start_service` warned - log plus echo, once per boot - when the image has
no cron package: the package writes both cron entries and neither fires.
That echo runs under procd, so an `opkg install` printed nothing about
cron while postinst's own stdout carried the banner and the CA-bundle
warning. postinst now calls the init script's `warn_cron_absent` (a new
`EXTRA_COMMANDS` verb) after the `sync_cron` calls, so the install session
names the loss. The check, the rc.d guard and the once-per-boot marker
stay owned by the init script, so the install path cannot drift from the
boot path.

### `make test` runs the whole unit suite, not one package

- The `test:` recipe was `go test ./tools/ipkbuild/`, so the local gate AGENTS.md documents as the shorthand for the Definition of Done's `go test ./...` never exercised `internal/changelogfrag` or `cmd/changelog-merge` — the two packages that decide the release notes — while build-ipk.yml ran them on every PR
- The recipe is now `go test ./...`, and `TestMakeTestRunsEveryPackage` reads it back out of the Makefile so the scope cannot narrow again with nothing failing (Closes #550)

### The LuCI db_path field refuses a path the keep set cannot follow

- The LuCI `db_path` field accepted any string: a relative value was stored and exported verbatim as `DB_PATH`, resolved by the gateway against its procd cwd (`/`) and left out of the sysupgrade keep set, because postinst's keep_dirs follows only a `/*/*` spelling — the page showed a saved path nothing used.
- The field now applies the same absolute-path rule `data_dir` already carries, with an error naming the expected form, and the empty submission still clears the option so the packaged layout stands.
- The shell harness pins the refusal: a relative or whitespace-carrying submission stores nothing and reports an error, a refusal keeps the stored path, and clearing the field deletes the option.

### feat(config): CLOUDFLARE_ACCOUNT_ID as UCI option

- Adds the `cloudflare_account_id` option, exported as `CLOUDFLARE_ACCOUNT_ID`
  only for a 32-hex-character value; every other spelling exports nothing and
  logs the refusal.
- Ships the option in `9router-go.config`, a same-rule `Value` field on the
  LuCI page, and a Cloudflare Workers AI section in `docs/OPENWRT.md`.
- Pins the export with harness cases: exported for 32-hex in either case,
  unset for empty, non-hex and wrong-length values.

### CLI tools: loopback URL reachable from UCI and LuCI

- `anthropic_base_url` and `ninerouter_url` (both default `''`) export `ANTHROPIC_BASE_URL` and `NINEROUTER_URL` — the loopback URLs the gateway's CLI-tools page and the connect flow read — only for a non-empty http(s) URL (scheme, host-port-path charset, 256-byte bound); empty exports nothing and a refused value is logged, not handed to the gateway
- The LuCI page carries both fields with the same guard, and docs/OPENWRT.md names each export, the rule and the empty default

### Azure OpenAI settings reach the service

- `azure_endpoint` exports `AZURE_ENDPOINT` only for an `http://`/`https://` URL whose bytes are the ones a URL carries; `azure_api_version` and `azure_deployment` export their variables for any value up to 64 characters (Azure's own deployment-name limit). Empty — the packaged default — exports nothing and the gateway keeps its own defaults (`https://api.openai.com`, `2024-10-01-preview`, the model's own name)
- The LuCI page carries the three fields with the same rules, so a spelling the service drops is refused beside the field instead of stored, and docs/OPENWRT.md names each variable, its gateway fallback and the refusal behaviour

### Reserved API key: the gateway's reserved key reaches the service

- `reserved_api_key` (default empty) is exported as `9ROUTER_API_KEY`, the key the gateway reserves for the operator and whose import it refuses to duplicate into a second row
- Only a value in the importer's own shape is exported — 32..256 characters of letters, digits, `_` and `-`; whitespace, an out-of-alphabet byte or an out-of-range length is refused with a log line instead of exported as a variable that matches nothing
- The LuCI page carries the field with the same empty-submission guard as the other secrets, and docs/OPENWRT.md names the export, the shape bound and the reservation semantics

### Jailbreak import: GitHub mirrors are UCI options

- `github_api_mirror` and `github_raw_mirror` (both default empty) export `GITHUB_API_MIRROR` / `GITHUB_RAW_MIRROR` only for a non-empty `http://`/`https://` value of at most 512 bytes; a refused value leaves a log line naming it and empty keeps GitHub itself in place
- The LuCI page carries the two fields and docs/OPENWRT.md ("GitHub mirrors (jailbreak import)") names the gateway reads and why a gh-proxy base with a path behind its host stays allowed

### feat(config): Antigravity OAuth app overrides as UCI options

- `antigravity_oauth_client_id` and `antigravity_oauth_client_secret`
  (empty default) export `ANTIGRAVITY_OAUTH_CLIENT_ID` /
  `ANTIGRAVITY_OAUTH_CLIENT_SECRET` only when set; the gateway keeps the app
  it ships with while either variable is absent.
- A value longer than 256 bytes is refused whole and logged, keeping a pasted
  blob out of the gateway's environment.
- LuCI fields for both, the secret masked with the same empty-submission
  guard the generated secrets carry; docs/OPENWRT.md gains an "Antigravity
  OAuth app" section.

### Web stealth executors: plain-HTTP flags reach the service

- `gemini_web_plain_http`, `deepseek_web_plain_http` and `grok_web_plain_http` (all default `0`) export `GEMINI_WEB_PLAIN_HTTP=1` / `DEEPSEEK_WEB_PLAIN_HTTP=1` / `GROK_WEB_PLAIN_HTTP=1` only when the option reads exactly `1`, matching the gateway's `os.Getenv(...) == "1"` reads
- The LuCI page carries the three flags and docs/OPENWRT.md names each export, the exact-`"1"` comparison and the fail-open nature of the switch

### test

- test(vm): prove the upgrade path with two package versions — after the feed reinstall the suite builds a bumped-version package from the shipped binary, installs it over the first with `opkg install`, and asserts the runtime copy is replaced, the new version is recorded and the service still answers `/health`; a parse gate keeps the block from being dropped (Closes #538)

### fix(changelogfrag): match an inlined fragment within its section

- `Merge` decided "already inlined" with a whole-file `strings.Contains`, so a fragment body that also sits under an older release was skipped as a duplicate: the entry never reached the new section and the release heading could be stamped with nothing under it.
- The skip now matches only against the section the merge folds into — the `[Unreleased]` body plus this tag's released section — so an entry quoted by an older release still gets its new entry, while a crash between the changelog write and the fragment removal (a same-tag re-fold) still dedupes.

### The LuCI ACL grants only paths a shipped file opens

- Dropped the `/tmp/9router-go-backup.out` read grant from
  `luci-app-9router-go/acl.json`: the controller captures the backup
  helper's output through a pipe, and the overview template reads only
  the pid file and the runtime-version file, so the entry was a read on a
  predictable `/tmp` path nothing reads.
- The shell harness now collects every path the shipped controller and
  overview touch and asserts the ACL's file grants are a subset of them,
  so a grant cannot outlive the code that reads it.

### The ELF identity guard covers a mixed-case architecture name

`archNameShape` is case-insensitive while the `archELFIdentity` table it feeds
is lowercase-keyed, so an `IPK_ARCHES` value that differed only in case passed
the shape check, missed the table and its payload was never read at all: the
build shipped a package with an unchecked binary under an architecture name
opkg can never match. `validateBinaryForArch` now folds the name to the table's
spelling before the lookup, and the mixed-case rows in
`TestRefusesPayloadForTheWrongArchitecture` refuse a 32-bit payload under
`X86_64` / `AArch64_Generic` while a mixed-case name with the matching payload
still builds.

### A colliding fragment number is reported beside a colliding body

`duplicateFragmentErrors` returned from inside the entry loop on the first
duplicate body, so a `.changes/` tree that collided on both kinds at once
reported only one: the operator renamed a file, re-ran the release, and met the
second collision at the tag step - after the version had already been bumped.
The loop now collects the body collision and keeps scanning, and a test case
pins both collisions arriving in one report.

## [v1.9.20-exp.1] - 2026-12-16

### The README gate job survives a runner with no Lua

The §5e controller section was gated only on the packaged controller file while §5d probed PATH for an interpreter, so a runner with no Lua reached `subprocess.run([None, ...])` and the harness died before its case summary. The section now carries the same probe: SKIP with a named reason, and the run still ends in the `N/N passed` line the README step greps for.

### The launcher and the keep list are covered by the shell harness

`9router-go.wrapper` and `9router-go.keep.d` were driven by zero harness
cases: the launcher's three behaviours - the DATA_DIR fallback read, the
NINE_ROUTER_PIDFILE write, and the `[ -x ]` runtime-copy selection over
/usr/libexec - and keep.d's listed paths had no assertion anywhere, so a
regression in the selection order (exec'ing the package binary first, or
`-f` instead of `-x`) or in the keep list shipped with a green harness.

One new harness section drives the real wrapper text with exec stubbed by
recording argv: a writable runtime copy is exec'd, not the package binary;
a non-executable one falls through; an absent data_dir reaches
/opt/9router; the pidfile is written for a service run and not for a CLI
run; and the keep list is exactly the four state paths, with neither
/etc/9router-go itself nor /opt/9router/bin in it.

### A disabled watchdog forks nothing but the switch read

Cron ran the watchdog every minute whatever the config said, and the
script read healthcheck_threshold, healthcheck_timeout and
healthcheck_backoff (three uci forks), evaluated the backoff file and forked
the init.d status call before the healthcheck and enabled switches told it
there was nothing to do. On a box with `option healthcheck 0` or
`enabled 0` - the documented way to turn the watchdog off - every one of
those forks still ran each minute.

The two switch reads now sit immediately after the file paths and before
every option read, so a disabled watchdog forks nothing but the switch read
that proves it. A shell-harness case runs the watchdog with
healthcheck=0 and asserts the init.d stub is never called, no probe runs,
and the only uci reads left are the switch itself.

### A failed watchdog restart is logged, and no quiet window is armed for it

The watchdog's restart was `... >/dev/null 2>&1 || true`, and the init's
`start_service` answers 1 when it cannot even mkdir the data dir. With
`healthcheck_backoff > 0` the quiet window was then written regardless, so
a failed restart left the gateway wedged AND suppressed the probe that would
have retried for backoff minutes, with no log line - and backoff > 0 is
exactly what an operator sets because the gateway needs time to come up.

The status is now captured, a failed restart is logged, and both windows -
the throttle marker and the backoff expiry - are armed only on success, so
the next failing probe run retries the restart. A shell-harness case runs
the watchdog with UCI_BACKOFF=10 against an init.d stub whose restart exits
1 and asserts the backoff marker is not written, the throttle marker stays
unset, and the failure is logged.

### The backup copy waits for the stopped gateway to exit, and confirms the restart

`stop_service` asks procd for a SIGTERM and returns immediately, and the
gateway's handler drains: it can still have SQLite open for writes when the
`cp` runs, the exact half-written page the script's header says the stop
exists to prevent. Symmetrically, the restart after the copy was
`... || true`, so a backup that took the gateway down could leave it down
while printing `saved ... to ...`, and the healthcheck's stop-gate then read
'not running' forever so nothing probed or restarted it.

The copy now records the pid before the stop and waits, bounded, for the
exit - a gateway wedged in shutdown warns instead of holding the backup
hostage - and `start_service` checks the init's status and confirms the
pidfile names a live process again, exiting loud when it did not. A
shell-harness case drives an init stub whose stop leaves a live pid for 3s
and asserts the copy is delayed until that pid is gone; a second case
asserts a gateway that did not come back up is a loud failure, not silence.

### The feed refuses an architecture outside the arch charset

The base URL was scheme- and field-checked before it was written, but the
architecture `detect_arch` returns was interpolated into the
`src/gz name url` line with no charset test. `DISTRIB_ARCH='mvebu extra'`
wrote a URL plus a stray field that opkg reads as a truncated path, and a
newline-carrying arch injected a second stanza the next `opkg update`
fetches.

`do_add` now refuses any arch outside `[0-9A-Za-z._-]`, naming it, before
anything is written. A shell-harness case drives the temp openwrt_release
with `DISTRIB_ARCH='mvebu extra'` and asserts the add refuses, names the
arch and writes nothing.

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

### The backup rotation prunes only the stamp `do_scheduled` writes

`do_prune` globbed `$BACKUP_DIR/data-*.sqlite`, so any operator save named
inside the backup dir - `data-1999-annual.sqlite`, `data-keep-forever.sqlite`
- matched the glob, took one of the `backup_keep` slots and was deleted by
the rotation. The documented "never pruned" promise only ever covered the
default manual target (`data.sqlite`, which lives outside `$BACKUP_DIR`);
a save placed beside the scheduled copies is the same promise.

Both globs now name the fixed-width stamp `do_scheduled` writes
(`data-[0-9]{8}-[0-9]{4}.sqlite`), so the rotation only counts and deletes
scheduled copies. A shell-harness case places an annual file and a
keep-forever file beside 8 scheduled copies and asserts both survive with
the scheduled count at 7.

### A charset-refused host is logged distinctly, naming the fallback

- The charset guard refuses any byte outside letters, digits, dot, colon
  and hyphen, then empties host — so a hostname with an underscore (a legal
  DNS label the runtime resolves) is refused and the service silently binds
  every interface, the opposite of the LAN-restricted bind the operator
  configured, with no log line separating a refused legal hostname from a
  value no parser would read. The service now logs
  `host '<v>' is refused by the charset test, using '' (all interfaces)`,
  the health check logs the same refusal naming its loopback fallback (it
  was silent), and the LuCI page's inline error names the charset test
  instead of claiming the value is not an address the gateway can bind,
  which is false for a legal hostname. An underscore hostname is still
  refused rather than allowed through.
- The harness pins all three surfaces: the init exports no HOST and logs
  the distinct line naming the all-interfaces fallback, the probe falls
  back to loopback and logs its line naming 127.0.0.1, and the page refuses
  with an error naming the charset test.

### The LuCI backup action can read its own tmp file

- The backup action `fs.readfile` and `fs.unlink` of
  `/tmp/9router-go-backup.out`, but acl.json granted no tmp path, and the
  readPaths ratchet matched only a literal double-quoted absolute path — a
  variable path was invisible to it. On a LuCI whose filesystem access is
  rpcd-mediated the read was denied, so Backup answered ok true with an empty
  message while the backup itself succeeded. The ACL now grants
  `/tmp/9router-go-backup.out`, and the ratchet resolves a `readfile`/
  `unlink` identifier argument to the constant it is assigned in the same
  file, so every argument, literal or constant, must appear in acl.json.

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

### Removing luci-app-9router-go reloads rpcd so the deleted ACL grant stops

- `postrm` cleared the two LuCI caches only. opkg deletes
  `/usr/share/rpcd/acl.d/luci-app-9router-go.json`, but rpcd reads its ACL
  set at load, so the exec grants for the init script and the backup helper
  stayed answerable until the next reboot or rpcd restart — a state the
  install path explicitly refuses to leave. The removal now carries the
  postinst's guarded `/etc/init.d/rpcd reload`, a no-op on 18.06 which has
  no rpcd, and the Go pin's postrm table gained the reload row.

### Fixed

- The firewall removal paths now check the `uci commit` status instead of
  discarding it: `openwrt/9router-go.init`'s `firewall_disallow_lan` logs
  `cannot commit the firewall config: the LAN rule is not removed` and returns 1
  (propagated by `start_service`), and `openwrt/prerm` moves its success log
  inside the success branch. A read-only `/etc` or a full overlay no longer
  leaves a committed LAN rule that is reported as removed.
  `openwrt/9router-go.init`, `openwrt/prerm`,
  `scripts/openwrt-shell-harness.py`

### `9router-go-feed` refuses a read error instead of blanking customfeeds.conf

- `do_add` and `do_remove` both piped `grep -v … || true` into a tmp file,
  which treated could-not-read the same as no-line-matched: grep exit 2 left
  tmp empty, the `mv` replaced customfeeds.conf with it, and every other
  registered feed was destroyed while the command answered 0 — the failure
  #310 fixed in postinst's `conf_write`, never carried to the second conf
  file this package owns. Both sites now capture the grep status, and on a
  status above 1 remove tmp, name the conf file and leave it unchanged.
- The harness drives both verbs against an unreadable conf and asserts a
  non-zero exit, the naming message, a byte-identical conf and no leftover
  tmp.

### The kiri suite refuses a dist dir with no luci ipk, naming the missing package

- `luci_ipk` was built and never existence-checked, and the guard at the
  install site tested a variable that is never empty — so a partial dist dir
  holding only the gateway walked into `kiri cp` failures, then opkg install
  failures, and ended FAILED with no line naming the missing file or the make
  command. The package pick now mirrors the gateway guard: name the expected
  filename, the VERSION it names, the make command, and exit 1 before a
  container is built. The dead `[ -n "$luci_ipk" ]` guard is deleted.
- The harness adds the executed case: a gateway-only dist dir must print the
  naming line and exit 1.

### A malformed `backup_time` is refused beside the field instead of dropped

- `backup_time` had no `o.validate`, so a typo such as `24:00` was dropped in
  `o.write` and Save reported success with the field silently reverting — the
  same "typo reads like an absent option" silence `log_format` and
  `mem_limit` already refuse. The field now carries `o.validate`, which hands
  the form the message shown beside it; the shared HH:MM helper backs both it
  and the write guard, so a generation that calls `write` directly still
  stores nothing.
- The shell harness asserts the ERROR conjunct on the `24:00` case, and the
  Go pin requires `o.validate = function` inside the backup_time block,
  bounded at the next `s:option(` so a later field's validate cannot answer
  for it.

### The suite survives a stolen port between the read and the bind

`free_port()` reads an ephemeral port and closes its socket, so nothing reserved
that port between the read and `serve_dir`'s bind. On a busy host another process
took the window and the suite died with `OSError: Address already in use` after
printing "serving … on 127.0.0.1:<port>" and before the first check, with
nothing torn down. The bind now retries on a fresh port, the bound server is
returned, and the guest is told the port that is really bound.

### The feed architecture is a fixture of the case, not of the host

`detect_arch` reads `/etc/openwrt_release` first, and `retarget()` left that path
host-dependent: absent on a Debian-family runner, so the branch was dead code and
every arch assertion measured the `opkg` stub. The path is now a temp file, so a
case can write `DISTRIB_ARCH='mvebu'` and see `/mvebu` registered — and with the
file absent the opkg fallback still answers.

### The backup helper's rewrites land on the paths the harness retargeted

`retarget_helper` applied its specific rewrites after `retarget()`, which had
already rewritten `/var/run` and `/etc/init.d/9router-go` — so the absolute
replacement matched the tail of the rewritten string and produced a doubled
`PIDFILE=<tmp>/<tmp>/run/pid`, a path that never exists. `service_running` then
answered 1 forever, `was_running` was always 0, and the restart-after-copy line
never ran in any case. The specific rewrites now go first, the stop/start verbs
are recorded instead of discarded, and a live pid in the retargeted PIDFILE
proves the path is the one the script reads.

### A wrong `--src` names what is missing instead of a traceback

The harness validated `--src` as a directory, so the LuCI app directory,
`scripts/` and an empty directory all passed and the first `open()` died with a
raw `FileNotFoundError`: no case ran and nothing said why. The harness now
requires the scripts it drives — the six packaged helpers plus the LuCI tree's
two — and exits with one line naming what is missing, the way a bad argument
does.

### A cache-restored OpenWrt image is verified before it boots

The download step's cache-hit branch returned "present from cache, skipping
download" before any digest check, and the cache step above restores exactly
those filenames — so a poisoned or truncated cache entry was booted unverified,
on a job whose header promises "verified before boot". The cache-hit branch now
runs the same `sha256sum -c` against `images.txt`'s digest the download branch
runs, and a poisoned file fails the step instead of the guest.
The cache branch pins the decompressed image's own sha256, not the archive's:
the cache restores `.img` files, so the list carries two digests per image
(gz for the download branch, img for the cache branch).

### The OpenWrt VM job states its own budget

The job's header claims ~25 minutes and its boot step is bounded at 40, but the
job itself set no `timeout-minutes`, so a hung harness, QEMU or cache step ran
to GitHub's 360-minute default — six runner hours on a half-hour job. The job
now carries `timeout-minutes: 45`, and a test requires the bound at the job
level, where a step's own `timeout-minutes` cannot stand in for it.

### A workflow curl against the GitHub API carries the token

The release probe was the one place a workflow called `api.github.com` itself
rather than through `gh`, and an unauthenticated call is capped at 60 requests
an hour per runner IP shared behind NAT — a 403 read as "no such release" while
the job already held `secrets.GITHUB_TOKEN`. The probe carries it (PR #131); the
new test walks every workflow and fails on any `curl … api.github.com` step
without a token, so the next unauthenticated call cannot land quietly.

### The watcher finds its tracker by title, not by a 100-issue window

`gh issue list --state open --limit 100` returns the newest 100 open issues,
and the tracker is the oldest by construction, so past 100 open issues it
falls outside the window, `EXISTING` answers empty and the daily job opens a
second "Upstream release available" issue — the duplicate the "One tracker at
a time" comment says cannot happen. The lookup now searches
`"Upstream release in:title"`, which GitHub answers without that bound, and a
stubbed dry run with 120 open issues proves both forms.

### `make version` answers `(missing)` instead of a raw error

The diagnostic target read `VERSION` and `version.json` with unguarded
substitutions, so a missing file printed `cat: VERSION: No such file or
directory` and an empty field while the target still exited 0 — a green-looking
`make version` on a tree a release could not be cut from. Each read now answers
`(missing)`, and the output is unchanged when both files are present.

### The runtime copy is replaced on any recorded difference

`docs/OPENWRT.md` and `AGENTS.md` said the package binary is copied over the
runtime copy "when the package is newer". The shipped gate in `openwrt/postinst`
compares inequality (`[ "$recorded" != "$PKG_VERSION" ]`), so the recorded and
package versions differing in either direction re-copies — a downgrade
included, which the harness case `a differing recorded version replaces the
runtime copy` already pins.

The sentence now says "whenever the recorded version differs — a downgrade
included, because the comparison is an inequality and not a 'newer' test", and
keeps the "package always wins" rule beside it. Docs only, plus a ratchet test
that holds the two written claims to the shipped gate.

### A local binary path holding an '=' survives the ipk-bins guard

`make ipk-bins` read the right-hand side of every `IPK_ARCHES` entry after the
last '=', while `IPK_ARCH_ARGS` and `tools/ipkbuild`'s `-arch` split cut at the
first one. A local binary path that holds an '=' (a filename may legally carry
one) was therefore refused by the recipe as an asset name — `x86_64=dist/bin=a`
answered the guard with `a` — while `make -n ipk` handed ipkbuild the whole RHS.
The recipe now cuts at the first '=', the same split the other two readers make.

### The service-control health example names the bound host

`docs/OPENWRT.md` printed `wget -qO- http://127.0.0.1:20130/health` as a
command that works as written, which is only true on an install that left
`host` unset: `9router-go.init` exports `HOST` only when the option is
non-empty, so a box that set one has no loopback listener and that exact
command is refused — on precisely the installs that set `host` to keep the
dashboard off the LAN.

The line now carries `# only with the default host`, the bracketed IPv6 form
`http://[<host>]:<port>/health` sits beside it, and the paragraph under it
says to use the address you bound. Docs only: the probe already reads the same
option and already brackets IPv6 literals, and the shell harness pins it.

### The release never lands above the `# Changelog` title

Two placements were wrong on the same code path. A title-only `CHANGELOG.md` —
`# Changelog` with no trailing newline — left `titleEnd` with no newline to
find, so it answered offset 0 with ok=true and both callers wrote the new
section above the title. And a 0-byte or whitespace-only file was read as
present by `Merge` (which then wrote an untitled release) and as absent by
`Assemble`, so the two entry points disagreed about what the same bytes meant.
`titleEnd` now reports the end of the last line when there is no newline, a
blank file is absent on both paths, and both write the `# Changelog` title.

### A failed $PYTHON pin is reported instead of silently replaced

`scripts/python` loops over `$PYTHON`, `python3`, `python` and `py` and execs
the first candidate whose probe passes. When the operator pinned `$PYTHON` to a
venv interpreter and that probe failed, the loop continued with no output, so
they silently got a different interpreter and every later failure was reported
against the suite rather than the pin. A failed `$PYTHON` now names the value
that did not run before the fallback continues.

### The launcher refuses an interpreter that is not a Python 3

`scripts/python` accepted any interpreter that answered `-V` and exited 0. A
Python 2 does exactly that, so on a host with no `python3` and a Python 2 as
`python`, both suites were exec'd under Python 2 and died on f-strings and
annotations — the launcher's own "install Python 3, exit 127" contract never
fired, and the operator saw a SyntaxError from the suite instead of a message
about the interpreter. The probe is now a Python-3 construct
(`sys.version_info >= (3,8)`), which a Python 2 answers with a non-zero exit,
so the same PATH now gets the install message.

### A cron verb with no state no longer uninstalls the watchdog

rc.common dispatches an EXTRA_COMMANDS verb by shifting the command name
away, so `9router-go sync_cron` delivers `$1=''` and `sync_cron on`
delivers 'on'. `cron_set` installs on exactly '1' and removes on
everything else, so both spellings deleted the health-check cron line,
exited 0 and printed nothing — a silent watchdog uninstall. The same held
for the scheduled-backup entry on `sync_backup_cron`.

Both verbs now guard the state: `0|1` pass, anything else prints the usage
and returns 1 without touching the crontab. Harness cases dispatch each
verb the way rc.common does — name shifted away, so the requested state
lands in `$1` — for the empty, spelled, absent and junk spellings, and pin
that `0` and `1` still install and remove.

### ipkbuild refuses an `-arch` name it cannot package

The `-arch` value is a path component, part of the `.ipk` filename and the
feed index's `Architecture` field, and nothing checked its shape: an arch
spelled `../../escaped` built a package outside `-out` (reproduced), a space
produced an unusable filename and broke the feed stanza, and the tool's own
promise that a refused build writes nothing never covered the name.

One regex guard now runs before any `MkdirAll`: letters, digits, `.`, `_`,
`+` and `-`, starting with a letter or digit — the shape every real OpenWrt
architecture name carries. Table rows in the existing wrong-architecture
test refuse `../../escaped`, `..`, `a b`, `x86_64/`, `/x86_64`,
`x86_64//evil`, `arm .`, `-arm`, `_arm` and `arch;reboot` with an error
naming the arch and an empty output dir, and the shipped names still build.

- test(ci): gate `gateway-release.yml`'s preflight asset list against `IPK_ARCHES` — the release preflight verified its own hardcoded pair of binaries, so adding or renaming an asset left it verifying the old pair: the preflight passed for a release whose new asset was missing and the download 404'd after the tag was cut.

### The watchdog's failure line names the URL it probed

The health check's failure line named only the port, so after the host
guard rewrote an unbindable host to 127.0.0.1 the log read the same either
way — the only visible symptom of the fallback firing was invisible — and
on a non-default bind the line could not say which address failed, which is
the difference between the gateway being wedged and the probe aiming at the
wrong address. The line now carries the probed URL, bracketed for an IPv6
literal.

A shell-harness case drives the shipped script with a failing probe and
asserts the recorded logger line, for a rewritten host and for an IPv6
literal.

- fix(luci): refuse a `data_dir` the runtime cannot use — the field accepted any string, so a relative path stored, postinst's `mkdir -p` ran it relative to `/`, and the keep-set pair named a path `sysupgrade` cannot reach; the page now refuses anything that does not begin with `/` or that carries whitespace, naming the expected form.

### The dashboard link now points at the configured bind host

The LuCI status page built its "Open dashboard" link from `SERVER_NAME` /
`HTTP_HOST` — the address the operator reached LuCI on — and ignored
`option host` entirely. With `host='127.0.0.1'` (the documented LAN-off
setting) a LAN browser followed a link to a port bound to loopback, and an
IPv6 bind was emitted unbracketed (`http://2001:db8::1:20130/`), an address
no browser resolves.

The link is now built from the configured bind: an IPv6 literal is
bracketed, a loopback bind renders a note instead of a dead href, and an
empty or every-interface bind keeps the shape-gated `SERVER_NAME`, because
the gateway listens on that address too. The request-derived value is still
rendered through `pcdata()`, and the shell harness executes the shipped
template's own preamble to assert the link address for each spelling.

- fix(luci): report the lock refusal as a failed backup instead of a successful one — the helper exits 0 when a concurrent backup holds the lock, so the refusal was mapped to `ok:true` and painted green beside the status badge; a backup that did not run now reports as failed.

### The dashboard session cookie can now be marked Secure from UCI

The gateway marks the session cookie `Secure` only when
`AUTH_COOKIE_SECURE=true`, and the package had no option to ask for it: an
operator terminating TLS in front of the package's `TRUST_PROXY` pair could
not get a Secure cookie from the package's config. A new
`option auth_cookie_secure '0'` is read with the same arithmetic guard
every boolean option in the init script carries and exports
`AUTH_COOKIE_SECURE=true` when it reads 1, beside the package's other
opt-in exports. The LuCI form carries the matching field.

The export is opt-in on purpose: the gateway sets `httpOnly` and
`SameSite=Lax` either way, and a browser that receives a Secure cookie over
plain HTTP never sends it back, so a dashboard reached over plain HTTP
would see every login fail. Harness cases pin the export for the `1`
spelling and its absence - with clean stderr - for every other one.

- fix(luci): answer ok:false when the init script's lifecycle action fails — the service endpoint ran `/etc/init.d/9router-go` and dropped its exit status, so a failed start/stop/restart was reported to the page as a success and the badge was painted green.

### The install banner prints the port the gateway will actually bind

postinst's banner read `option port` raw while the service clamps the same
option to 20130 outside 1-65535, so `option port 99999` printed
http://<router-lan-ip>:99999 while the gateway bound 20130: the operator's
first click failed on a value the package itself had rejected. A 0, a
non-numeric value and a 20-digit spelling printed the same way. The read now
carries the init script's own length-plus-range guard.

A shell-harness block drives the shipped postinst text with each rejected
spelling and asserts the exact `Dashboard :` line the banner prints, plus a
valid port that must survive unchanged.

### The health check no longer leaves its failure counter behind on a stopped gateway

The watchdog's stop-gate exits 0 without touching either state file, while
only the success path clears them: a gateway deliberately stopped for an
hour - a backup copy in progress, an operator's `stop` - kept its failure
counter and its backoff expiry, so the next failing run restarted the
gateway after ONE failure instead of THRESHOLD, and the backoff window
suppressed probes for a quiet period the stop should have cleared. The
gate now clears both files before its two exit-0 branches, the same clean
slate the success path leaves.

A shell-harness case per procd spelling (`not running`, `stopped`) writes a
counter reading 5 and a backoff marker a day out, runs the probe, and
asserts neither file survives.

- docs(readme): correct the layout the README documents and run its verifying block in CI — `--src .` was the gateway repo's layout; the packaging files live under `openwrt/`, so the documented harness invocation died in a traceback on `src/9router-go.init`. The table rows now carry the `openwrt/` prefix, the kiri row names all six releases, and `build-ipk.yml` executes the block the README documents instead of a second copy of the command.

### The LuCI backup action no longer writes root's output through a predictable /tmp path

The dashboard's Backup now button redirected the backup helper's output
through `/tmp/9router-go-backup.out`: rpcd ran the helper as root with a
shell redirect onto that predictable path, so a local user who pre-created
a symlink there had root truncate and write the link's target. The action
now reads the helper's stdout through `io.popen` directly - the captured
output never needed a file - and `BACKUP_OUT` is gone.

The command's exit status rides back on the pipe as a final tagged line,
because Lua 5.1's popen close answers only whether the pipe closed and
never how the command exited: the ok flag that separates a reported saved
path from a reported failure message survives the change on the oldest
supported Lua.

A shell-harness case runs the shipped controller with the predictable path
pre-created as a symlink to a sentinel and asserts the sentinel is
untouched after `action=backup`.

- fix(release): refuse when curl is missing instead of skipping the upstream preflight — the check was wrapped in `if command -v curl`, so a host without curl printed the full release plan and exited 0 with the tag unchecked; the refusal now always runs and its outcome is echoed into the plan.

- fix(ci): pass the repository_dispatch payload through `env:` instead of the shell — `${{ github.event.client_payload.* }}` in a `run:` block is expanded before the shell parses the script, so a dispatch payload ran as code in a `contents: write` job before the tag guard.

- fix(changelog): refuse a stray positional argument and quote TAG in the Makefile — a leftover argv word was dropped and the fragments folded anyway; a tag with a space now fails naming the argument.

### `DB_PATH` is now a UCI option, and postinst keeps the directory holding it

The gateway resolves the database through `DATABASE_URL` and then `DB_PATH`,
with `DATA_DIR/db/data.sqlite` as the default, and it creates the directory
holding the file itself. On OpenWrt neither had a UCI surface, so an operator
with a USB mount could not keep the database off flash — and a hand-edited
wrapper left postinst archiving `/opt/9router/db`, a path nothing wrote,
while the live database sat outside every keep set. The new `db_path ''`
option is exported as `DB_PATH`, and postinst derives the sysupgrade keep
pair through one helper: the directory holding `db_path` when it is set and
`DATA_DIR/db` otherwise, beside the uploads directory. The record in
`/etc/9router-go/sysupgrade-data-dir` now holds the `data_dir` and the
`db_path` it came from, so a `db_path` that moved replaces the directory it
left and an older single-line record still derives its own pair.

### `BASE_URL` is now a UCI option, exported only as a checked http(s) origin

The gateway reads `BASE_URL` directly and its `ssoBaseURLRequired` logic
makes the `oidc` start and `saml` acs flows refuse the request when it is
unset and the request did not arrive over TLS, so an operator whose
dashboard origin is plain-LAN had no reachable SSO login. The new
`base_url ''` option exports `BASE_URL` when it is a non-empty `http://` or
`https://` value carrying the host charset the `host` option uses — a
whitespace-carrying value, a path, a scheme-less host or a non-http(s)
scheme exports nothing and is logged naming the value — with a LuCI field
and a docs section beside it.

### `MAX_JSON_BODY_SIZE_MB` is now a UCI option, exported with the gateway's own bound

The gateway reads `MAX_JSON_BODY_SIZE_MB` as a first-class key (default
10 MiB, bound 1..1024) and treats an out-of-range value as a boot failure,
which on OpenWrt is a procd respawn loop. No environment file or `.env`
exists on a router, so an operator whose largest request bodies exceed
10 MiB had no supported ceiling override and got a hard `413`. The new
`max_json_body_mb '0'` option is exported as `MAX_JSON_BODY_SIZE_MB` only
when it is a whole number 1..1024 — the gateway's own bound mirrored, with
the magnitude bounded before the range test — so a typo can never fail the
boot; anything else exports nothing and is logged naming the value, and `0`
(the default) means "the gateway's own ceiling" as silently as an absent
option. A LuCI field and a docs section ship with it.

### `9router-go-feed add` refuses a base opkg cannot parse

- Only the scheme was checked. A base with a newline wrote an injected second `src/gz` line opkg then fetched; a base with a space wrote a URL that ended at the space with the rest read as the line's comment, so the real feed 404s with nothing naming the cause. A base with whitespace, `#` or a backslash is now refused beside the scheme test, and `feed_line` writes the line with `printf '%s\n'` instead of busybox `echo`, which reads backslash escapes through.
- The harness adds four refusal cases (space, newline, hash, backslash), each asserting a non-zero exit and a byte-identical customfeeds.conf.

### The backup lock backs off when its pid file is not written yet

- `take_lock` published the lock with `mkdir` but wrote the holder's pid after it, so a second run in that window read an empty pid, called it dead and stole a live lock — two copies on one target, and the loser's EXIT trap removing the winner's lock. The lock is now stolen only when the pid file exists and its pid is dead; a missing or empty pid file backs off (exit 0) for the holder that is still starting.
- The harness adds `a lock with no pid file backs off and touches nothing`.

### The undo rotation no longer destroys the undo generation before the copy

- `do_restore` rotated the rollback (`<db>.before-restore.1` deleted, `<db>.before-restore` renamed to `.1`) before copying the replaced database to `<db>.before-restore`; when that copy failed on a full disk the restore was not applied and both undo generations were gone. The copy now lands on a staged `.before-restore.new` first, the rotation runs only on success, and the move into place is last — the same staged-name pattern the restore's own database copy already uses.
- The harness adds `a failed undo copy keeps both undo generations` and `a good restore still rotates after the failed undo copy`, forcing only the undo copy to fail.

### postinst restarts the service so an upgrade takes effect

- `openwrt/postinst` called `/etc/init.d/9router-go start` on every install; on the upgrade path prerm leaves the old process running and procd's `start` skips a running instance, so the pre-upgrade binary kept serving until a reboot. It now calls `restart` (stop before start), matching the init script's own promise that postinst restarts the service itself.
- The harness adds the case `postinst restarts the service instead of starting it`, which asserts the init-call log holds a `restart` and no bare `start`.

### `trusted_proxies` is checked entry by entry before the service exports it

`start_service` exported the UCI list verbatim, and the gateway's
`ParseCIDRList` skips an entry it cannot parse instead of failing: a
hand-edited `option trusted_proxies '192.168.1.0/33'` was exported and the
gateway trusted only the parseable entries, so with `trust_proxy` on, a range
with a bad mask was silently untrusted while nothing anywhere said so. Every
other export in the init script is guarded; this one now is too. A busybox
per-entry test (a canonical dotted quad or an IPv6 literal with RFC 4291's
trailing dotted quad expanded, plus an optional `/bits` with no leading zero)
runs before the export, one bad entry refuses the whole list rather than the
good half being exported, and the refusal names the entry in the log.

### Fixed

- `prerm` deleted the runtime copy without waiting for the process to die: the
  init-script stop is asynchronous, and when opkg has already removed the init
  script both calls fail silently, so the `rm` ran against an inode a live
  process was still exec-ing — an orphan holding the port with the package gone.
  prerm now captures the pid before the stop and polls for the process to
  disappear (bounded, one second apart) before unlinking the artifacts. Covered by
  a new shell-harness case: RED before (the copy was gone in 0.1s with the process
  alive), GREEN after (435/435); a prerm with no pid file still finishes at once.

### Fixed

- Every `opkg upgrade` re-enabled a deliberately disabled service: postinst called
  `enable` unconditionally and prerm exits early on the upgrade argument, so an
  operator who ran `disable` had the rc.d links recreated by every upgrade and the
  service came back at the next boot. `enable` is now skipped when opkg passes the
  previous version as the second argument; a fresh install is still registered.
  Covered by a new shell-harness case: RED before (`configure 1.9.13` still called
  `enable`), GREEN after (437/437).

### The VM suite owns a private work directory

Every run shared one fixed `$TMPDIR/vm-9router-go`, so two concurrent runs
overwrote each other's diagnostic stderr file and the directory accumulated
dumps between runs — the file a diagnosis read could be the other run's. Each
run now takes a `vm-9router-go-<random>` directory and removes it in a
`finally`, after the summary and the QEMU stderr tail have been printed.

### Fixed

- A runtime copy that cannot exec was left in place whenever the version record
  already matched: the replace gate is `[ ! -x $runtime ]` or a version difference,
  and `-x` checks a permission bit, so a truncated or wrong-architecture copy
  survived an upgrade while the launcher preferred it unconditionally — postinst
  reported installed and procd respawned a broken binary forever. The gate now
  probes the copy with `version` and replaces it when that fails, whatever the
  record says. Covered by a new shell-harness case (RED before: the unrunnable copy
  stayed in place with a matching record; GREEN after: 436/436); the harness's
  package-binary stub is runnable so the up-to-date case stays provable.

### A VM failure summary carries QEMU's own stderr

`launch()` tees QEMU's stderr to a file and the only readers were the KVM to
TCG retry: the failure summary printed the serial dump alone, so a QEMU that
died mid-suite, a bad image or a bad accelerator reported serial output that
carries none of the reason. The summary now prints the stderr tail under its
own header, and the handle is closed in the `finally` so the file carries
everything QEMU wrote. `--image /nonexistent` now reports
`Could not open '/nonexistent'` in the summary instead of an empty serial dump.

### Fixed

- A single failed grep in `conf_write` destroyed the operator's entire keep list:
  grep exits 2 on a read error or a bad pattern, and the `|| : > tmp` branch then
  handed an empty file to the `cat` that replaces `/etc/sysupgrade.conf`, so one
  failed grep wiped the keep set while the function returned 0 and the install
  printed success. A status above 1 now deletes the tmp, logs the failure and
  returns 1 without touching the operator's file. Covered by a new shell-harness
  case driving the shipped function against a write-only sysupgrade.conf: RED
  before (the whole list gone, no log, exit 0), GREEN after (436/436).

### The VM suite's assertion layer is importable again

The QEMU existence check ran at module import, so `sys.exit` fired before any
test could run: the file could not be imported anywhere, and the
`Serial.command` / `command_retry` / `check` assertions had no unit test and
could not get one without QEMU installed. The check now lives in
`qemu_binary()`, which raises `RuntimeError` when the binary is absent and is
called by `main()` — the same message, at the same point in the run, with the
module importable everywhere.

### The two default secrets are generated at install time

The gateway reads `API_KEY_SECRET` and `MACHINE_ID_SALT` from the environment
with hardcoded fallbacks, and the package neither generated nor exported
either: every install ran the published default of both — an API key and a
machine id that are the ones printed in the repository — with no option and no
page to rotate one through.

postinst now fills each once beside `jwt_secret` with the same
generate-once-then-keep shape, the init exports each only when its option is
set, and the LuCI page carries masked fields with `jwt_secret`'s
empty-submission guard so an untouched Save cannot blank a generated secret.
Rotating either is a `uci set` on the option; leaving it empty hands the box
back the gateway's own default.

### Fixed

- `healthcheck_timeout=99999` was accepted: the magnitude bound only rejects
  six-or-more digits, so the value passed into `wget -T`, and because busybox crond
  runs its jobs one at a time a single stuck probe blocked the scheduled backup
  behind it for up to 27 hours. The probe deadline is now bounded to the cron
  interval: a value over 60 uses 60. Covered by a new shell-harness case: RED before
  (`-T 99999` in the recorded argv), GREEN after (434/434).

### The respawn sentence matches the shipped two-argument form

The doc claimed procd "respawns a crashed process up to 5 times per hour and
then stops trying". The shipped init sets `respawn 3600 5` — the two-argument
form, because the third `retry` argument does not exist on 18.06 — which means
procd restarts at five-second intervals for as long as the process keeps
crashing. The sentence now says that, and names what bounds the loop (the
health check's throttle and the port, host and mem_limit clamps) instead of
promising a give-up that never happens.

### Fixed

- A clock step backwards could leave the probe suppressed for hours or days: the
  quiet window was honoured whenever `now` was below the stored expiry with no upper
  bound, and the marker is written as `now + BACKOFF*60` against the clock of the
  restart, so an NTP correction afterwards left an expiry far in the future and every
  probe exited 0 while a wedged gateway stayed wedged. The expiry is now clamped: a
  value past `now + BACKOFF*60` is reset and the probe runs. Covered by a new
  shell-harness case: RED before (a marker an hour past the window suppressed the
  probe), GREEN after (433/433).

### The gateway's Cloudflare trust switch is now an option

The gateway reads three trust switches — `TRUSTED_PROXIES`, `TRUST_PROXY` and
`TRUST_CLOUDFLARE` — but the package surfaced only the first two and exported
only `TRUST_PROXY=true`, so an operator terminating the dashboard at
Cloudflare had no supported way to enable trust the gateway already knows how
to apply.

`trust_cloudflare` is an option in the config with the same boolean guard
`trust_proxy` carries, is exported as `TRUST_CLOUDFLARE=true` only when set,
and is documented and fielded on the LuCI page beside `trust_proxy`.

### The documented firewall rule matches the script

The doc listed `src`, `proto`, `dest_port` and `target` and omitted `enabled`, which the init script sets on every rule it owns — a hand-written rule that leaves it out is silently disabled. The rule now carries `enabled=1` and names the shape the script writes: an anonymous section matched by `name`, repaired in place rather than duplicated. A ratchet reads the option names out of the script, so an option added there fails until the doc names it.

### A stored `0` is clamped, not a described mechanism

The healthcheck paragraphs explained a restart on every failed probe and a `wget -T 0` hang, but both values are clamped in the shipped script before either comparison runs — a stored 0 produces neither. Each paragraph is now one line: 0 (or any out-of-range value) is read as the shipped 3 / the shipped 5.

### Fixed

- A gateway that cannot start was restarted every `healthcheck_threshold` minutes
  forever: the restart armed no window and carried no throttle, and with the shipped
  `healthcheck_backoff=0` nothing limited it, so an unstartable binary was restarted
  from cron on every run of failures with no procd part in the decision. The restart
  now records its epoch in `/var/run/9router-go-healthcheck.restarted` and is refused
  inside `max(healthcheck_backoff, healthcheck_threshold)` minutes; the probe keeps
  running, and a healthy probe clears the marker. Covered by a new shell-harness
  case (RED before: two restarts from six failing probes; GREEN after: one restart,
  one throttled line, 430/430).

### `open_lan=0` no longer reads as a closed door

Three files said the default kept LAN access closed, while the init script's rule only ever **adds** an ACCEPT rule: with the default `host=''` the listener binds every interface, so the dashboard is reachable wherever the `lan` zone accepts input — OpenWrt's default. `docs/OPENWRT.md` and `openwrt/9router-go.config` now say `open_lan=0` writes no rule of its own and closes nothing, and name `host=127.0.0.1` (or a tunnel address) as the switch that keeps the listener off the LAN.

### A wildcard `host` is probed on loopback, not bracketed

The doc promised an operator who set `host='::'` for dual-stack that the watchdog probes `http://[::]:port/health`, while the shipped probe maps `''`, `0.0.0.0` and `'::'` to `127.0.0.1` — the documented URL was the one the script never fetched, and `0.0.0.0` was not documented at all. The configuration section now names all three wildcard spellings and says the probe reaches them on loopback, and two harness cases plus a doc ratchet hold it.

### A harness case no longer inspects the host's /db

The empty-data_dir case ended with `not os.path.isdir("/db")`, which inspects
the machine running the suite: a host that happens to have a `/db` failed the
case for no reason, and a root run of a genuinely regressed script created
`/db` on the host instead of failing. The case now asserts what it claims — the
retargeted default data dir resolves and no `db` directory appeared beside the
sandbox root — beside the existing exit-code and stderr assertions.

### The LuCI app ships a postrm

Removing `luci-app-9router-go` left its menu entry cached: LuCI 19.07+ caches controller and menu discovery under `/tmp`, and only the postinst cleared those files. A `postrm` now ships the same two `rm -f` lines, run on removal.

### Fixed

- `warn_cron_absent`'s comment claimed the marker lives in `/etc/9router-go`, "so a
  fixed box never warns again", while the code writes `/var/run` (tmpfs) and the
  warning repeats on every boot. The comment is the defect — a marker on flash
  would be a write every boot for a warning nobody needs repeated — and it now
  states the shipped once-per-boot contract. Covered by a new shell-harness case:
  RED against the comment's claim (a third boot still warned), GREEN against the
  shipped contract (429/429).

### A release whose assets are still uploading is filed as pending

When a channel was behind but its assets were not fetchable yet — upstream
announcing a release before both binaries finish uploading — the script reset
the channel to current and fell into the both-current branch, which closed the
tracker and commented that both channels were current while upstream was
ahead. The daily schedule then closed and reopened the issue inside every
upload window.

The skipped channel is now tracked as deferred, the close branch is gated on
it, and its row is filed marked "(assets pending)": the tracker shows upstream
is ahead and names why the release cannot be packaged yet.

### A missing file is a FAIL, not a traceback

Cases read files the shipped script may not have written — the crontab table on
an image with no cron package — and `open(...).read()` on a missing path ended
the whole run in a traceback before the summary printed. `text_of()` already
returned `None` for a missing path but was defined 1,700 lines below the cases
that needed it, so nobody could call it.

It now sits next to `run()` at module scope, and the four sites that read a
possibly-missing file use it with `or ""`, so a missing file is an ordinary
named FAIL with the full summary after it.

### The mode table AGENTS.md promises is now enforced

`TestIpkArchiveLayout` checked member presence only, so nothing read the tar headers: flipping the init script to 0644 shipped unexecuted with every test green. A new `untarGzWithHeaders` helper plus an eighteen-row table assert the 0755/0644 split across both packages, naming the member and both modes when a row fails.

### Fixed

- A failed `uci commit firewall` was swallowed and the firewall reload ran on the
  uncommitted config anyway: with a read-only `/etc` or a full overlay, the reload
  loaded the previous committed config while `start_service` exited 0 claiming the
  rule allows the port, and the rule vanished on the next boot with no trace. The
  commit status now decides the reload: on failure the allow path logs one line
  naming the port and `start_service` answers non-zero. Covered by new
  shell-harness cases (RED before: reload ran, start exited 0; GREEN after:
  429/429). The harness's stub `uci` gained a failable `commit` and the firewall
  reload rewrite became observable.

### A harness that cannot run says so, instead of dying mid-suite

Every path the suite splices into generated shell text is built from the temp
directory or from `--src`, and two of those splices are not quoted: a space
word-splits inside the prelude's `eval` or a redirection, and the run dies
mid-file with no summary. This repository supports Windows developers on
purpose, where spaced profiles are the norm.

The harness now refuses before any case runs — if `TMPDIR`'s directory or
`--src` holds a byte outside `A-Za-z0-9._/-`, it prints which one and what to
change and exits 2 — and the `CFG_data_dir` splice goes through `shquote()`,
which is what every other CFG value already did.

### The `Packages` pair is replaced atomically

`Packages` and `Packages.gz` were written one after the other in place, so a failure on the second left the previous `.gz` beside the new plain index: opkg reads the `.gz`, sees no update, and a feed that has one appears to have none. Both files are now staged as `.tmp` and renamed only after both writes succeed.

### A rebuild no longer leaves the previous version's `.ipk` beside the new index

A rebuild into an existing `-out` left both versions' packages in the arch directory while the index named one, and `scripts/collect-ipk-assets.sh` copies every `*.ipk` in that directory into the release — so a tag pushed from a dirty tree shipped two versions of both packages. The build now prunes the `.ipk` files its own packages supersede, per architecture, before writing the index.

### A blank fragment no longer survives the fold

`ApplyMerge` removed the fragments `readFragments()` returned, and
`readFragments` skips an empty body, so a blank fragment was left behind by
every fold. One surviving blank file was also enough to fail the release:
`release.sh` decides by `*.md` presence, so a blank-only folder ran the merge —
which answered "no fragments to merge" and aborted the release after the
version was bumped.

The removal now walks the directory and deletes every entry `isFragment()`
accepts, blank ones included, and a folder of nothing but blank files is a
no-op fold rather than an error: the changelog keeps exactly what it had and
the blank file is cleared.

### Fixed

- With no `/etc/config/firewall` (an image with no firewall package, or a config
  deleted by hand) both firewall functions returned 0 silently: `open_lan=1`
  reported a successful start with LAN access still closed and `open_lan=0` reported
  success with nothing removed, with no logger line on either path. Each
  missing-config early return now logs one line naming the config (and the port on
  the allow path). Covered by a new shell-harness case: RED before (only the
  `started on port` line appeared), GREEN after (430/430), start exits 0 both ways.

### `@VERSION@` is substituted in every control member, not just postinst

`withVersion` covered the main package's postinst only, so a `prerm` or the LuCI
postinst that wanted the version shipped the literal token — the landmine AGENTS.md
names, because nothing downstream fails on a leaked placeholder. Every control-archive
member of both packages now goes through the substitution, and a table appends the
placeholder to `prerm` and the LuCI postinst and fails on any occurrence left behind.

### Fixed

- `log_file` was exported whenever non-empty, with none of the guards the other
  options carry: the gateway opens it with `O_CREATE` relative to its cwd (`/` for a
  procd instance), so a value like `gateway.log` wrote `/gateway.log` — a flash write
  on a wear-sensitive device, gone on reboot, while the option claimed it was being
  written. `LOG_FILE` is now exported only for an absolute path; a relative value
  logs one refusal line and exports nothing. Covered by a new shell-harness case
  (RED before: no `LOG_FILE` guard; GREEN after: 428/428).

### A big-endian payload no longer passes the architecture guard

e_machine was read as a little-endian u16 without checking EI_DATA, so a big-endian
payload with the right class and machine built a package that died at exec with
"Exec format error" — the guard had validated a byte-swapped number. The comment
above `elfIdentity` already claimed every packaged architecture is little-endian;
`validateBinaryForArch` now checks it, requiring ELFDATA2LSB (1) and naming the byte
in the rejection.

### A fragment whose entry is already inlined folds only once

`ApplyMerge` writes the changelog before it removes the fragments, by
design, so a crash between the two leaves an entry inlined while the
fragment file survives. The next fold rendered it again, and the release
notes printed the same line back to back.

A fragment whose body is already in `CHANGELOG.md` is now skipped and
named on stderr, so the duplicate is reported rather than dropped
silently. A second fold of the same tag with nothing new to add leaves
the changelog exactly as it is instead of stamping a heading with
nothing under it.

### A relocatable object can no longer ship as the package binary

`elfIdentity` read EI_CLASS and e_machine only, so an ET_REL payload passed the
architecture guard: the class and machine matched, the package built, opkg installed it,
and the router could not exec it — the failure the guard exists to prevent. e_type
(`data[16] | data[17]<<8`) is now read too, and only ET_EXEC or ET_DYN are accepted. The
rejection names the type, e.g. `a relocatable object (ET_REL), but aarch64_generic needs
an executable (ET_EXEC or ET_DYN)`.

### A repeated fold lands inside the section it already has

`Merge()` never looked at whether `## [<tag>]` was already in CHANGELOG.md.
The documented manual path — fold, find a missed fragment, fold the same tag
again — then wrote a second, identically titled section, and `release.yml`'s
awk extractor stops at the second heading, so the first section's entries
silently vanished from the release page.

The merge now finds a line-anchored, tag-anchored `## [<tag>] - <date>` line
and folds into that section: the heading and its existing entries stay
exactly as they are and the new entries are appended at the end of that
section. A quoted heading in prose is still not a section, and a one-character
shorter tag still cannot match a longer one.

### The release-notes step no longer carries a second fragment order

`release.yml` re-implemented the fragment order in shell (`cut -d- -f1 | sort -rn`)
beside `internal/changelogfrag`'s `naturalLess`, and the two disagree: a non-numeric
name sorted last where the Go renderer put it first, an empty fragment was included, and
a path with a space corrupted the `cut` so the entry never reached the notes at all.
The block was also unreachable — `scripts/release.sh` folds and deletes the fragments
before it cuts the tag, so on a tag push `.changes/` is empty. The fallback is deleted;
the curated section and the commit log still cover the only release path.

### Fixed

- The `enabled` gate's early return skipped `sync_cron` and `sync_backup_cron`, so a
  gateway disabled with `option enabled 0` kept both crontab entries: the health probe
  ran once a minute against a deliberately down service, and the scheduled backup
  kept rewriting `/etc/9router-go/backup` forever. The disabled branch now removes
  both entries (and warns when cron is absent) before returning. Covered by a new
  shell-harness case: RED before (both tagged lines still present), GREEN after
  (430/430), operator cron jobs untouched.

### The release matrix and `OPENWRT_VERSIONS` cannot drift apart

The supported release list existed twice — the hard-coded `matrix: openwrt:` block in
`.github/workflows/build-ipk.yml` and `OPENWRT_VERSIONS` in the `Makefile` — with
nothing comparing them, so a release added to one list left `make ipk-all` and CI
building different sets with every gate green. A new test reads both lists and fails in
both directions, naming the list a gained release is missing from.

### Fixed

- `start_service` returned 0 at the `enabled` gate before the firewall reconcile, so
  a service disabled with `option enabled 0` still committed the
  `9router-go-allow-lan` ACCEPT rule. The rule survived every boot with nothing
  listening on the port, and only `prerm` or an explicit `open_lan=0` start removed
  it. The disabled branch now calls `firewall_disallow_lan` before returning, so the
  rule follows the option in both directions, as docs/OPENWRT.md promises. Covered by
  a new shell-harness case (RED before: the disabled start left the rule committed).

### A tag that cannot build a matchable heading is refused

`Merge()` rejected only brackets in the release tag and then used the tag
verbatim in the `## [<tag>] - <date>` heading. The release page extracts those
notes with `awk "/## \[$TAG\]/"`, so a tag carrying a space produced a heading
the extractor can never match and the notes silently fell back to the commit
log; a newline inside the tag broke the section boundary itself.

The tag as given is now checked with `isTagBytes`, mirroring the Makefile's
`VERSION` case — the same definition the rest of the repository uses — and any
byte outside `0-9 A-Z a-z . _ + -` is an error naming the tag. The bracket
guard is subsumed by that set, and the tag is no longer trimmed into the
heading, so a trailing space fails loudly instead of quietly renaming the
release.

### `make version` prints the tag this tree cuts

The third line ran `git describe --tags --always`, so it printed HEAD's describe
rather than the tag the `VERSION` file names: `tag derived: v1.9.18-exp.6-125-g44b0eaf`
beside `VERSION: 1.9.18-exp.11`, two releases in one output. `--always` cannot fail,
so the `|| echo '(no tag)'` fallback was dead in addition to being misleading. The line
now prints `v$(cat VERSION)` — the tag `scripts/release.sh` cuts and `release.yml`
verifies.

### Added

- The shell harness now pins the LuCI session secret's untouched-Save
  guard: an empty `jwt_secret` submission leaves the stored secret intact
  and a typed value still replaces it. The Go test's comment claimed this
  guard was pinned, but nothing asserted it — deleting the guard blanked
  the secret on every Save with both suites green.
  `scripts/openwrt-shell-harness.py`

# fix(ipkbuild): refuse a zero-byte packaging asset instead of shipping it

read() returned an empty file as-is, so an empty control.in fell back to the
hardcoded identity fields and an empty 9router-go-feed shipped. One check in
read() now refuses it, naming the asset.

### Fixed

- The LuCI page's numeric fields now refuse the values their readers clamp
  away, through one shared `numeric_cap` helper carrying each reader's own
  bound and floor: `auto_update_interval_hours`, `backup_keep`, `mem_limit`,
  `nofile_limit`, `healthcheck_threshold` and `healthcheck_timeout` no
  longer show a saved number the runtime never uses.
  `openwrt/luci-app-9router-go/luasrc/model/cbi/9router-go/main.lua`

# fix(ipkbuild): refuse an architecture named twice on -arch

Two entries with one arch name built twice into the same directory, the
second .ipk overwrote the first, and the Packages rewrite hid it. A repeated
name is now refused before anything is written.

### Added

- The ipkbuild suite now runs `luac -p` (luac5.1 first, the version the
  package targets) over both packaged Lua members, so a syntax error in the
  LuCI controller or CBI model fails the build instead of shipping with the
  byte-pins green. `tools/ipkbuild`

# fix(ipkbuild): reject a -base-url carrying whitespace

The URL was interpolated into the line-oriented Packages index verbatim, so a
newline injected a stanza opkg reads as a second package. Space, tab, CR and
LF are now refused before anything is written.

### fix(backup): refuse a zero-byte backup instead of restoring it

`do_restore` checked only existence (`[ -f "$in" ]`), and a zero-byte file is
exactly what a copy that ran out of disk leaves behind: restore moved it over the
live database, exited 0 and printed 'restored' — the running gateway left on an
empty database with nothing anywhere saying so. A backup now has to carry bytes
before anything is staged: `[ -s "$in" ]` exits 1 with
`"$in is empty, not restoring"`. The docs record the refusal and a shell-harness
case pins the live database byte-identical after a refused zero-byte restore.

### Fixed

- The release path's only test gate now runs `go test ./...`, `gofmt -l .`
  and `go vet ./...` instead of one package, so a `v*` tag build exercises
  `internal/changelogfrag` and the two gates the Definition of Done lists.
  `.github/workflows/build-ipk.yml`

### The ACL's init-script exec grant is pinned

The LuCI controller runs `/etc/init.d/9router-go` for the Start/Stop/Restart
buttons, but only the backup helper's exec grant was asserted — losing the
init-script line from `acl.json` failed no test while every service button
answered rpcd "Permission denied". `tools/ipkbuild/main_test.go` now asserts
both paths carry an `exec` grant.

# fix(ipkbuild): reject a -version that cannot name a file

A version carrying a separator or `..` packaged an artifact the feed index
named as something else, so opkg downloaded a file that did not exist. The
shape is now checked before anything is read or written.

### A stopped gateway no longer reads as running

The LuCI page and the backup helper answer `kill -0` on
`/var/run/9router-go.pid`, and the launcher writes it on every start — but
nothing removed it on exit, so a stale or reused pid reported a dead gateway as
running. `stop_service` now removes the file, `prerm` removes it too, and
`start_service` truncates it before the instance is spawned. Three harness
cases pin the behaviour, including the "stop the service, then the pidfile path
must not report running" gate.

### Fixed

- `VERSION`, `openwrt/control.in` and `version.json` now end with exactly
  one newline, and `bump-version.sh` writes `VERSION` with
  `printf '%s\n'` instead of `echo -n`, so a one-line hand append to
  control.in can no longer produce `License: MITMaintainer: …`. A
  table-driven ratchet over the repo's text files keeps it.

### fix(backup): take the backup lock in do_restore

`copy_state` took the `mkdir` lock because two interleaved writers on the live
database drop committed transactions; `do_restore` is a fourth writer of the
same file — it stops the service, deletes `$db-wal` and moves a different
database over it — and took none. A restore that interleaved with a LuCI
**Backup now** or a cron save deleted the `-wal` of a copy in flight, dropping
the committed transactions that backup had reported saving. The lock block is
extracted into `take_lock()` and `do_restore` calls it before anything is staged
or deleted, so a held lock leaves the live database byte-identical. The docs now
record that restore obeys the same lock, and a shell-harness case pins it.

### Fixed

- The VM job's scope filter now matches `scripts/python` — the launcher both
  suites run through — and the two release helpers whose only coverage is
  their Go tests, so a PR touching any of them no longer skips the only job
  that exercises it. `.github/workflows/openwrt-vm-test.yml`

# fix(release): single-quote the tag-matching awk program

The program that lifts the tag section out of CHANGELOG.md was inside a
double-quoted shell string, so the shell rewrote it and every v* tag push
published raw commit subjects instead of the curated notes. It is now
single-quoted with the tag passed through -v.

### fix(postinst): strip trailing slashes from data_dir before using it

Only an empty data_dir was normalised, so `/opt/9router/` read as a custom
directory: postinst appended `/opt/9router//db` beside the keep.d drop-in,
recorded a non-default value, and the next install with a plain `/opt/9router`
found the two dirs different and churned another pair. Trailing slashes are now
stripped in a bounded loop (a length guard keeps a lone `/` from becoming the
empty string the default branch owns), so every spelling of a directory is the
same path. Two shell-harness cases pin the slashed custom dir and the slashed
default.

## fix(init): a host typo is the same respawn loop the port clamp fixed (Closes #31)

`host` was exported unchecked and the health check probed the same value, so a
URL, a path, whitespace or a host:port pair reached `HOST`: the gateway exits
on start, procd restarts every 5 seconds for an hour, and the watchdog
restarts the wedged process every threshold minutes forever. Both scripts now
refuse the same spellings with their own fallback — all interfaces for the
service, loopback for the probe — while IPv6 literals pass through. Harness
grew to 128 cases; RED on the unpatched scripts shows the defect verbatim.

### fix(postinst): match the keep-set removal as literal paths, not regexes

`conf_write` built `grep -v -e "^$old_dir/db$"` from the operator's own path, and
a data_dir is operator input: a dot in `/mnt/a.b` is a regex any-character, so a
recorded `/mnt/a.b` also matched the hand-written `/mnt/axb/db` keep line and
deleted a sibling directory's archive when data_dir moved. The write path already
matched literally (`grep -qxF`), so read and write disagreed about what a path
is. Both call sites now pass the plain paths and `conf_write` uses `grep -vxF`; a
shell-harness case pins the dot-dir beside its one-character sibling.

### The LuCI page escapes the Host header it reflects

`overview.htm` interpolated `http.getenv("HTTP_HOST")` into the dashboard link
with a bare `<%= hostname %>`, which LuCI renders unescaped — a crafted Host
reflected onto the admin page. The value is now shape-gated (`^[%w_%.%-%[%]:]+$`)
and rendered with `<%= pcdata(hostname) %>`, and a pin in
`tools/ipkbuild/main_test.go` fails if either half is lost.

### fix(postinst): append the keep-set pair per path, not per pair

The `/etc/sysupgrade.conf` append was gated on `grep -qxF "<data_dir>/db"`
alone. When an operator's file already carried the db entry but not the uploads
entry, the uploads line was never written: the flash kept the database and lost
every uploaded logo, and no later install repaired it because the db line was
still present. The append now runs a per-path loop — each path is checked and
appended on its own — so a half-written pair is completed and a complete pair is
left alone. Two shell-harness cases pin the half-present pair and the second
install over a complete one.

### Fixed

- `bump-version.sh` refuses a version that is not newer than the current
  `VERSION`, using the release-line/pre/expn rule the gateway-release
  workflow already uses, so a bump can no longer move the version (and the
  stable manifest) backwards.
- The stable manifest is computed and verified before `VERSION` is written
  last, so a failed manifest edit can no longer leave the tree on the new
  `VERSION` with the old manifest. `scripts/bump-version.sh`

# fix(keep.d): keep the two small files, not all of /etc/9router-go

The keep list carried the whole directory, scheduled database backups
included, into sysupgrade's RAM-staged tarball. Only runtime-version and
sysupgrade-data-dir are named now.

### The Layout block states the backup path's flash cost and prune rule

The layout table listed `/etc/9router-go/backup/  database backups` with no note
that it is flash-resident or how it is pruned, so the wear decision was made
from a bare row. The block now names the location, the per-copy size and the
rule: scheduled runs prune to the newest `backup_keep` copies, the manual
`save <file>` target is never pruned.

### fix(postinst): terminate the last line before appending to sysupgrade.conf

The keep-set append assumed `/etc/sysupgrade.conf` ends with a newline. An
operator-edited file that does not left the last line and the first appended path
concatenated (`/mnt/db-no-newline` + `/mnt/data/db`), so sysupgrade never
recognized the db entry and the database was discarded by the next "keep
settings" flash — and no later install repaired it, because the db line was
present. postinst now adds the terminator first when the file is non-empty and
its last byte is not a newline, using `tail -c 1` (busybox, present on 18.06).
A shell-harness case pins the no-final-newline shape.

### The VM suite's `--version` is not make's `VERSION`

`docs/OPENWRT.md` discussed `VERSION=1.9.18-exp.6 make ipk` and the `VERSION`
file inside a passage about the VM suite's `--version` flag, so the two names
read as one variable. The passage now states that `VERSION=<release> make ipk`
selects the gateway release and `--version` on the VM suite names the release
the packages carry — the two must match the same `v<version>` tag.

### Fixed

- kiri test suite selects the package `VERSION` names instead of the
  lexicographically last glob match, so a dist directory holding
  `exp.9` and `exp.10` no longer tests the older build and reports PASS
  for it. `scripts/openwrt-kiri-test.sh`

### The architecture matrix names three asset shapes

`docs/OPENWRT.md` said every OpenWrt architecture name is served by one of "those
two" release-asset shapes, while the Makefile's asset guard accepts three
(`linux-amd64`, `linux-arm64`, `linux-amd64-noavx`) and the same sentence named
`linux-amd64-noavx` as unselectable. The paragraph now lists the three shapes
the guard accepts, keeps `linux-amd64-noavx` out of the default `IPK_ARCHES`,
and closes with "one of those three".

# fix(feed): check all three CA bundle paths postinst knows

The https preflight tested only ca-certificates.crt, so an image carrying
cert.pem or a bundle under /etc/pki was warned about a missing ca-bundle.
All three paths postinst checks are now tested.

### The VM command names the right ipk directory after `make ipk-all`

`make ipk` writes `dist/ipk/x86_64/`, which is what the documented QEMU command
passes, but `make ipk-all` writes `dist/ipk/<release>/x86_64/` (`IPK_OUT` gains
the release subdirectory when `OPENWRT_VERSION` is set). `docs/OPENWRT.md` now
tells the reader to pass `--ipk-dir dist/ipk/<release>/x86_64` after
`make ipk-all`, instead of failing with no packages found.

### The kiri SKIP row names when it is reachable

The release table showed `25.12 and later | SKIP` unconditionally, but the
default `VERSIONS` list in `scripts/openwrt-kiri-test.sh` stops at `24.10.8` —
only passing a newer release with `--versions` reaches a SKIP. The row now says
so.

### fix(init): keep root's crontab 0600 when cron_set stages a new table

`/etc/crontabs/root` is written 0600 by `crontab` itself, and it holds every
job's argv — a scheduled-backup line carries the helper's path and whatever
tokens an operator put in its arguments. `cron_set` staged the new table with
`: > $tmp` under the inherited process umask (0644) and renamed it over the
operator's crontab, so the first sync widened the whole table to world-readable.
`cron_set` now sets `umask 077` before it stages, and a shell-harness case pins
the mode across two syncs of an 0600 crontab.

### `luci-compat` is a prerequisite, installed before the app

The "LuCI variants" section offered `opkg install luci-compat` after the app
install, while the package ships `Depends: luci-base` on purpose (`luci-compat`
does not exist on 18.06) and the postinst hint fires after the fact. On a stock
21.02+ image a reader who followed the old text installed a page that never
appeared. `docs/OPENWRT.md` now shows the two install lines in order and names
why the dependency cannot be declared.

### fix(init): load the config before sync_backup_cron reads it

`sync_backup_cron` is dispatched by rc.common as an `EXTRA_COMMANDS` verb, and
rc.common never runs `config_load` for such a verb — only `start_service` did.
The two `config_get` reads therefore answered their defaults (`off`, `03:30`)
on a box configured `daily`/`weekly`, so `9router-go sync_backup_cron 1` removed
the scheduled-backup cron entry. postinst calls it before start, so every install
and upgrade deleted the entry and then re-created it — two crontab rewrites and
two cron restarts each time. The verb now runs `config_load "$NAME"` first, so it
reads the schedule wherever it is dispatched from. The shell harness's
`config_load` stub became faithful for the same reason: a no-op there let every
read answer its default, so the shipped verb passed 13 cases it should have
failed.

# fix(feed): strip trailing slashes before the scheme case

The arch is appended to the base with one slash, so a base carrying a
trailing slash registered `http://host//x86_64`. Trailing slashes are now
stripped before the scheme case is matched.

### The first-boot login guard is described correctly

`docs/OPENWRT.md` claimed a fresh install accepts the well-known default
password only from the router itself, without naming why a remote login is
refused. The paragraph now states the shipped behaviour: with
`initial_password` empty the gateway keeps its built-in default and refuses a
remote session with "Default password must be changed" until the password is
changed from the router's own loopback, and setting `initial_password` provides
the first password — `INITIAL_PASSWORD` is exported at every start, not only
before the first one.

### `log_format` is not "ignored" — it is not exported at all

The docs said a `log_format` value other than `text`/`json` is ignored, so a
typo read like an absent option. The init script exports `LOG_FORMAT` only
inside its `text|json` case arm, so any other value exports nothing and the
gateway keeps its own built-in default. `docs/OPENWRT.md` now names that export
rule in the prose and in the inline `uci set` comment.

### fix(ci): make `scripts/release.sh` runnable and its GitHub calls authenticated

Every `gateway-release` dispatch failed at **Cut the release** with
`./scripts/release.sh: Permission denied` (exit 126): a Windows checkout
(`core.filemode=false`) had committed the release scripts as `0644`, and a Linux
runner will not execute them. The index now carries `100755` for every
`scripts/*.sh`; the workflow runs `bash ./scripts/release.sh` so a lost mode
cannot block a release again; and `build-ipk.yml` asserts the index modes so a
`0644` commit fails review rather than a release.

The release-existence check also called `api.github.com` unauthenticated, where
a shared runner IP answers 403 and `curl -f` reported it as "no such release".
The workflow step and the `release.sh` preflight now send `GH_TOKEN` when one is
set.

### fix(host): refuse a bind address that is not a canonical dotted quad

`option host` reached the runtime behind a character-set test alone for any
colon-free value, while Go's netip accepts an IPv4 address only as a
canonical dotted quad — four fields, each 0-255 with no leading zero.
`192.168.001.1`, `192.168.1.999`, `1.2.3.4.5` and `192.168.1.` were
therefore exported as HOST, the gateway's lookup failed on start and procd
respawned it every 5 seconds for an hour; the health check probed the same
unbindable URL every minute and the watchdog restarted it every
`healthcheck_threshold` minutes on top of that. The LuCI field stored the
same spellings with no error, so the page showed a Listen address the bind
never used. `v4_quad_ok` now guards the option in the init script, the
health check and the LuCI host field, falling back to all interfaces (and
probing loopback) with the logd line naming the change; a value whose bytes
are not all digits and dots stays a hostname the runtime resolves. The
shell harness carries the RED/GREEN pair (21 cases) and the LuCI
host-field pin grew the guard's shape.

### fix(host): the host guard refused four characters and accepted every other one

- The `host` guard in the init script, the health check and the LuCI page was a reject-list of four characters (a space, a tab, `/`, `=`), so any other byte that is neither an address nor a hostname reached `HOST`: a pasted `user@192.168.1.1`, a stray `192.168.1.1;reboot`, a glob `host*`, a trailing `~`.
- `netip.ParseAddr` refuses each of those and `net.Listen` fails the lookup, so the exported value exited the gateway on start and procd restarted it every 5 seconds for an hour — the respawn loop the clamp exists to prevent. The probe built `http://user@192.168.1.1:<port>/health` out of the same value, an address busybox wget cannot parse, so the watchdog restarted a healthy gateway every `healthcheck_threshold` minutes. The LuCI page stored the spelling and kept showing it while the service dropped it.
- The test is now the allow-list all three layers share — letters, digits, `.`, `-` and `:` (an IPv6 literal's separator), the set Go's own parsers read. Every accepted spelling is unchanged: a dotted quad, a hostname, an IPv6 literal and its RFC 4291 dotted-quad forms, zone ids and bracketed forms still refused.
- A harness case per layer pins each of the eight spellings that used to pass (`366/366` after, 24 red before).

### Fixed

- **Health check: the IPv4-mapped probe test accepted a quad that is not the mapped form.** The probe URL special-cased every host starting with `::ffff:` that carried a dot as the IPv4-mapped spelling and aimed plain IPv4 at the last field. Go's `netip` reads only the quad in the final two groups as mapped and binds anything else as an ordinary IPv6 address, so `::ffff:0:192.168.1.1` was probed at `192.168.1.1` while the gateway answered on `::ffff:0:c0a8:101`: every probe failed and the watchdog restarted a healthy gateway every `healthcheck_threshold` minutes. The URL case now strips the two groups the quad stands for and requires exactly `::ffff` (or `0:0:0:0:0:ffff`) before them; every other literal keeps the bracketed URL. `docs/OPENWRT.md` (Configuration, host) said `2001:db8::192.168.1.1` was probed as plain IPv4, which the shipped code never did; the sentence now names the mapped form only.

### Scheduled backups: a `backup_time` that is not exactly HH:MM falls back to 03:30 again

`backup_cron_line` in `9router-go.init` split the option on the first and
the last colon and guarded the two extracted fields, never the shape of
the value that produced them: a second colon sailed past both guards, so
`12:30:45` rendered the scheduled backup at 12:45, `12:` at 12:30 and
`9:30:00` at 09:00 — valid cron times, written silently, at an hour
nobody asked for, while the LuCI page refuses the same value and the
runtime's own fallback comment promises 03:30 for a malformed one. The
value's shape is checked first; anything that is not exactly HH:MM falls
back whole, the way the missing-colon case always did.

### Scheduled backups: a `backup_time` with a lone zero no longer loses a cron field

`backup_cron_line` in `9router-go.init` dropped the leading zero of
`backup_time`'s two fields with a plain parameter expansion, which also
eats a lone `0`: `0:0` (midnight), `0:30` and `10:0` are spellings the
parser accepts, but the zero rendered empty and the cron entry was
written with no minute, no hour, or both — a line cron cannot parse, so
the scheduled backup silently never ran while every start reported
success and the page kept showing the time the operator typed.

The two field strips now carry the length guard every other numeric strip
in the package (`port`, `mem_limit`, `nofile_limit`, `backup_keep`, the
health check's threshold, timeout and backoff) already carries: `0:0`
renders `0 0 * * *`, `0:30` renders `30 0 * * *`, and `10:0` renders
`0 10 * * *`. The two-digit spellings an operator usually types
(`03:30`, `23:59`, `00:00`) render exactly as before.

### LuCI: the Listen address field now refuses what the service refuses

The LuCI `host` field validated with the platform's generic `host` datatype and
carried no guard, while `9router-go.init` exports `HOST` only for a spelling it
can bind — an IPv4 address, a hostname, or an IPv6 literal, RFC 4291's
dotted-quad spelling of an address's low 32 bits included — and falls back to
every interface for any other; the health check reads the same option with the
same rule. The page stored the spellings the service refuses (a host:port
pair, a MAC's six hex groups, a truncated address, `:::`) and kept showing one
while the bind silently fell back to every interface, and the dotted-quad IPv6
spellings the runtime binds were left to the platform's parser.

The field now carries the runtime's rule the way `trusted_proxies` and
`backup_time` do: `v6_group_count` and `is_ipv6_literal` settle whether a
colon-spelled value is an address at all, `v6_expand_quad` rewrites a trailing
dotted quad to the two hex groups it stands for, an empty submission deletes
the option (the service's own default), and a refused submission leaves the
stored address standing. What the page accepts is what the service exports.

### fix(healthcheck): the all-hex IPv4-mapped host probed a host fragment, not the address

- The probe's URL case took the IPv4-mapped branch on the assumption that the
  host value ends in a dotted quad, so `${host##*:}` read the address out of
  the last field. The same mapped address written all in hex
  (`::ffff:c0a8:101` for `::ffff:192.168.1.1`) carries no dot, and the last
  field is then one group of the address: the probe URL became
  `http://101:20130/health`, a host nothing serves.
- The init script's host guard accepts that spelling, so `HOST` was exported
  and the gateway bound 192.168.1.1 while every probe failed, the counter
  reached the threshold, and the watchdog restarted a healthy gateway every
  `healthcheck_threshold` minutes forever.
- The mapped branch now requires the dotted quad it was written for. A mapped
  spelling with no quad is an IPv6 literal like any other and gets the
  bracketed URL that names the address the gateway binds; the dotted-quad
  mapped forms keep the plain-IPv4 URL they always had.
- The shell harness proves it: four new cases fail against the unfixed script
  with the broken URLs (`http://101:20130/health`, `http://0001:20130/health`)
  and pass with the fix. `docs/OPENWRT.md` names both probe spellings.

### fix(host): bind the dotted-quad IPv6 literals the runtime reads

- `host` now accepts RFC 4291's dotted-quad IPv6 spellings (`::ffff:192.168.1.1`, `2001:db8::192.168.1.1`): the quad is expanded to the two hex groups it stands for before the charset test, so the service binds the address the operator chose instead of falling back to all interfaces. `netip` parses these spellings and Go's listener binds the IPv4-mapped form to the IPv4 address, so the old guard refused values the runtime reads.
- The health probe reaches the IPv4-mapped spelling as plain IPv4 (`http://192.168.1.1:<port>/health`) instead of loopback, so the watchdog no longer restarts a healthy gateway every `healthcheck_threshold` minutes for a mapped bind.
- A quad with a leading-zero or out-of-range octet, one that is not the address's final fields, and a zone id are still refused — the same spellings `netip` refuses.

### Fixed

- **LuCI `trusted_proxies` refused the unspecified IPv6 address and its catch-all CIDR.** The form's guard counted non-empty groups before judging a colon-spelled address, so `::` and `::/0` were answered with "Trusted proxy entry is not an IPv4 or IPv6 address or CIDR" — spellings the gateway reads with netip, and the exact counterparts of the `0.0.0.0` / `0.0.0.0/0` the same field already stores. Both spellings are now accepted; every other refusal (over-long groups, doubled `::`, a lone trailing colon, leading-zero octets and prefix lengths) is unchanged.

### LuCI: trusted_proxies refuses leading-zero octets and prefix lengths

The LuCI `trusted_proxies` field accepted IPv4 spellings Go's `netip` refuses — a
leading-zero octet (`192.168.001.1`) and a leading-zero CIDR bits field
(`192.168.1.0/024`, `fd00::/08`) — so the page stored and showed a list the
gateway never reads. The field now refuses those spellings beside its existing
`/33` and `/129` refusals; five new shell-harness cases pin the behaviour
through the stub-CBI round of the shipped `main.lua`.

### fix(changelog): the assembled changelog splices into a quoted mention and buries its title

`internal/changelogfrag.Assemble` renders `CHANGELOG.md` plus the pending
fragments, and its `splice` was the one path that never got the two guards the
release path carries. The `## [Unreleased]` heading was searched as a
substring, so a released entry quoting the marker mid-sentence was treated as
the section itself: the newest fragment landed inside that quote and split the
entry's sentence in half, below a released section. And with every entry already
folded into a release there was no heading to splice into, so the block was
prepended above the `# Changelog` title and the title sat in the middle of the
document. `merge.go` already fixed both — `unreleasedHeadingIndex` is
line-anchored and `insertRelease` keeps the title through `titleEnd` — so
`splice` now uses the same two helpers and both renderers agree. Two
`TestAssemble` cases pin the spellings and failed against the old code.

### fix(init): refuse a colon-spelled host that is not an address

The `host` guard in the init script and the health check read a value
carrying two colons or more as an IPv6 literal, which is the shape of one
but not proof of one: a MAC's spelling (`aa:bb:cc:dd:ee:ff`) and a
truncated address (`fe80:12:34`) were exported as `HOST`, the gateway
cannot bind either (it exits on start and procd respawns it every 5
seconds for an hour), and the health check probed
`http://[fe80:12:34]:20130/health` forever, restarting the already
respawning gateway every `healthcheck_threshold` minutes. Both scripts now
accept a colon-spelled value only when it is an address — eight groups of
one to four hex digits, or fewer with exactly one `::` — and fall back to
the packaged default (`''` in the service, `127.0.0.1` in the probe) with a
logd line naming the value. The rule stays identical in the two scripts so
the service and the probe can never disagree about one config value, and
`docs/OPENWRT.md` now names the refused spellings beside the ones it
already listed.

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

- `fix(init)`: `auto_update_interval_hours` is now bounded for magnitude before the `AUTO_UPDATE_INTERVAL_HOURS` export test reads it, like every other numeric UCI option; a wider-than-five-digit value reads as 0 (the gateway's own interval) instead of making busybox `[` fail the compare with `integer expected` and silently exporting nothing.

### test(vm): the marker checks are satisfied by the console echo

Three QEMU-suite assertions read a marker the guest command itself prints,
while `Serial.command()` returns the console echo of the sent line and strips
only its own completion token, so `"DATADIR_OK" in out` (the fatal data-dir
check), `"LUCI_OK" in out` and `"DBKEPT" in out` were true for a failed tmpfs
mount, a missing LuCI controller and a removed database. Each now asserts the
command's exit status, the shape the `INSTALL_RC`, `NETCFG_RC` and `rc=`
checks already use, so a full rootfs, a broken LuCI tree or a deleted
database fails the suite instead of walking on into a degraded install.

- the health probe bounds `healthcheck_threshold` with a floor: zero passed
  the shape and magnitude guards, and the restart compare is `fails -ge
  threshold`, so a single failed probe restarted the service — and every
  failing probe after it, once a minute, on a box that was never wedged.
  The packaged 3 is the answer.

### A zero health check timeout is no deadline at all

`healthcheck_timeout` was bounded from above only, so `0` passed the numeric
guard and both length tests and the probe ran as `wget -q -T 0`. busybox wget
reads a zero deadline as no deadline — the read alarm behind `-T` is cancelled
— so a listener that accepts the connection and never answers hangs the probe
for as long as the kernel holds the socket open. A gateway with a wedged
listener is exactly the case the watchdog exists to catch, and it never fires;
and because cron runs its jobs one at a time, the scheduled backup entry behind
the probe never runs either.

The timeout now carries a floor beside its ceiling, the same shape the init
script applies to `port`, `mem_limit` and `nofile_limit`, so a value that
cannot mean "seconds per probe" is the shipped default. `healthcheck_threshold`
and `healthcheck_backoff` keep their existing bounds: 0 is meaningful for both
(restart on the first failure, and off).

The shell harness grew two cases (248 total) that drive the shipped script
against a zero timeout and assert the probe carries the shipped deadline; on
the unpatched script the probe ran with `-T 0`.

### Fixed

- The `host` guard in `9router-go.init` and `9router-go-healthcheck` read "a
  colon may only appear among hex digits", which told an IPv6 literal from a
  host:port pair but let a pair whose host part is all hex digits through:
  `abcd:20130` was exported as `env HOST` (the gateway cannot bind it, exits
  on start, and procd restarts it every 5 seconds for an hour with nothing in
  the log) and probed as `http://[abcd:20130]:20130/health`, an address busybox
  wget cannot parse — every probe failed and the watchdog restarted a healthy
  gateway every `healthcheck_threshold` minutes forever. The health check also
  transcribed the rule more weakly than the init script implements it, so an
  IPv6 zone id (`fe80::1%eth0`) and an IPv4-mapped IPv6 (`::ffff:10.0.0.1`)
  passed the probe guard while the init refused them. One rule shape now runs
  in both scripts: a value with a colon is a bind address only when every
  character is a hex digit or a colon and it carries two colons or more.
  `docs/OPENWRT.md` already promised this behaviour for host:port pairs.

### test(vm): prove the served feed instead of asserting True

The feed path's positive branch passed `True` as the check's condition, so no
guest output could ever fail it. Measured on the images CI boots the branch is
also unreachable: 18.06.9 and 23.05.5 both fetch `Packages.gz` (200), both 404
on `Packages.sig` and both drop the unsigned list, so `opkg install 9router-go`
answers "Unknown package" and the else branch runs — with or without
`option check_signature 0`. Nothing then read the index the guest had fetched,
so a served index naming another build (a stale `Filename`, a `Version` from the
previous release, a `Size` that does not match the `.ipk`) reported PASS.

The positive branch now reads opkg's own record of what the by-name install
left behind, and the branch that runs reads the served index back over the URL
`9router-go-feed add` registered and asserts its stanza names the build this
repo shipped. docs/OPENWRT.md's claim about what the suite proves gains the
version record it was missing.

### fix(healthcheck): the watchdog's magnitudes are bounded before the probe reads them

- `healthcheck_threshold` with a value no POSIX shell can parse (a 20-digit
  option) made `[ "$fails" -ge "$THRESHOLD" ]` answer with an error instead of
  an answer, so the restart never fired: a wedged gateway stayed wedged
  forever and cron mailed `[: …: integer expected` to root every minute.
- `healthcheck_timeout` was handed to `wget -T`, and busybox wget refuses a
  value it cannot parse (`wget: invalid number`) with a non-zero exit, so every
  probe of a healthy gateway counted as a failure and the watchdog restarted it
  every `healthcheck_threshold` minutes.
- `healthcheck_backoff` had the same failing test in both arms, so an oversized
  value left the quiet window unarmed and the restart churn going.
- Each field is now bounded to the widest number that still means anything and
  falls back to its own default, the shape `port`, `mem_limit`, `nofile_limit`,
  `backup_time` and `backup_keep` already carry.
- Five harness cases pin the new behaviour; four of them fail against the
  unfixed script with the shell's own error text and the unnormalised probe
  URL.

- `do_prune` bounds `backup_keep`'s magnitude before its range test: an
  oversized numeric option made `[` fail to parse instead of answering, and
  busybox arithmetic wrapped `total - keep` to a positive number, so the
  rotation's early return never fired and every scheduled backup was deleted.

### The release-asset test asserted its own literals, not the Makefile

`TestReleaseAssetNamesDocumentsTheContract` was the only test standing between
the build and a `GOOS/GOARCH`-shaped `IPK_ARCHES` suffix, and it could never
fail: the loop iterated three constants it carried with itself. The suffix it
was written to catch was always a Makefile value — `x86_64=linux/amd64`, which
404'd the first PR-branch CI run because the asset is `9router-go-linux-amd64`.
The assertion now reads `IPK_ARCHES` from the Makefile, keeps the recipe's
local-path carve-out (`/*`, `dist/*`, `./*`), and adds the other edge: a suffix
the release does not publish fails against the fetchable list in
`docs/RELEASE-ASSETS.md`.

### A numeric `backup_time` longer than the shell can parse no longer reaches the crontab

`backup_cron_line` in the procd init script clamped the `backup_time`
fields with bare range tests (`[ "$hh" -gt 23 ]`). The digit guard passed a
20-digit field - a stuck key in backup_time - and `[` fails a value it
cannot parse ("integer expected") instead of answering, so the clamp never
ran: the raw field was written into `/etc/crontabs/root`, where cron cannot
parse the line, and the scheduled backup never ran while every start
reported success. The two reads now bound the field's length before the
range test (a usable HH/MM field is at most two digits), the same
magnitude guard `mem_limit` and `nofile_limit` carry, so the documented
03:30 fallback wins for every value the shell cannot compare. The shell
harness drives the shipped `sync_backup_cron` verb with an oversized hour
and an oversized minute and pins both the fallback line and a clean
stderr.

### Fixed

- `port` was clamped for syntax and range, but never for magnitude: `[`
  parses its operands as integers and fails a value too large to hold
  ("out of range") instead of answering, so a numeric option longer than an
  integer — a pasted 20-digit number from a restored config or the CLI —
  skipped the clamp entirely. `start_service` exported the unbindable value
  as `PORT` and wrote it into the firewall rule's `dest_port`, which is
  procd respawning a gateway that exits on every bind with nothing in logd
  naming the port, and the kernel rejecting an oversized `dest_port`, so
  the LAN rule is broken the same way. `9router-go-healthcheck` read the
  same option into the probe URL, so every probe failed and the watchdog
  restarted a healthy gateway every `healthcheck_threshold` minutes forever.
  Both readers now test the length before the value, exactly the way
  `mem_limit` and `nofile_limit` already do: any 6-digit number is already
  above 65535, so the length test keeps the parse safe and settles the
  range in one step.

## Fixed

- `start_service` read `data_dir` and used it as a path with no guard, so an
  empty option — a LuCI form that never wrote the field, a hand-edited
  `option data_dir ''` — sent the empty value to `mkdir -p "/db"` at the
  filesystem root: created on a writable overlay, refused on a read-only
  image (where the service then refused to start at all), and in both cases
  an empty `DATA_DIR` was exported while the keep list archives
  `/opt/9router/db`. `postinst`, `prerm`, the backup helper and the launcher
  all map an empty or absent value to `/opt/9router`; the service is now the
  one reader that did not, and the guard is the same `case` shape the five
  booleans already carry.

### fix(healthcheck): an empty `enabled` option no longer stops the watchdog

- `9router-go-healthcheck` compared `enabled` and `healthcheck` as exact
  strings, so a present-but-empty option took the wrong branch: an empty
  `enabled` made the probe exit 0 while the init script — which maps anything
  that is not `0` or `1` to the option's default and starts the service — came
  up normally. The wedged-listener case that needs the probe was left
  uncovered, with no log line to show it.
- Both reads are now guarded the way `9router-go.init` guards the same two
  options: anything that is not `0` or `1` is the option's default, so an
  absent option and a set-but-empty one answer identically in both scripts.
- Two shell-harness cases run the shipped probe text against a UCI stub
  carrying `main.enabled=` and assert it still fires and counts the failure.

### Fixed

- `fix(init): open_lan and trust_proxy read their default on a non-boolean value`
  instead of a shell arithmetic error. `start_service` reads five booleans, and
  three of them already mapped anything that is not `0` or `1` to the option's own
  default; `open_lan` and `trust_proxy` were the two that went straight into
  `[ ... -eq 1 ]`, so an empty option (a LuCI form that never wrote the select, or
  a hand-edited `option open_lan ''`) answered `[: bad number` on every start and
  took the branch on the error status rather than on a value — the same promise
  docs/OPENWrt.md makes for every boolean option, which these two broke. The same
  error swallowed `trust_proxy 'true'`, the spelling an operator copies out of the
  gateway's own `TRUST_PROXY=true`.

## Fixed

- The LuCI `trusted_proxies` guard judged an IPv6 entry against a
  hex-and-colon charset, so RFC 4291's alternative form — the low 32 bits
  written as a dotted quad (`2001:db8::192.168.1.1/64`,
  `2001:db8:1:2:3:4:192.168.1.1`, `::ffff:10.0.0.1/128`) — was refused next to
  the field while the gateway's `ParseCIDRList` parses it with `netip` and
  accepts it. The dotted quad is expanded to the two 16-bit groups it stands
  for before the group/colon rules run, so one set of rules judges both
  spellings; the forms `netip` refuses are still refused, including a quad that
  is not the address's final two groups and an octet outside 0-255.
  `docs/OPENWRT.md` and `openwrt/9router-go.config` name the accepted spelling.

### Fixed

- `docs/OPENWRT.md` told the operator to download the `ipk-packages` artifact from a build run. `build-ipk.yml` uploads one artifact per OpenWrt release (`ipk-<release>`, 14 days each); `ipk-packages` is only the directory `release.yml` merges them into, so a reader following the doc found nothing to install. The doc now names the shipped form, and `TestBuildArtifactNamesMatchTheDocs` fails if the artifact name the doc promises stops being the one the workflow uploads.

## Fixed

- `TestPackagesIndexMatchesFiles` checked the `SHA256sum` a feed stanza carries
  for length only, while its own comment promises that "a wrong SHA256sum is
  reported as a corrupt package". Any 64-hex-char value passed, including a
  digest of the wrong bytes — a stanza that does not describe the `.ipk` beside
  it makes every `opkg install` of that package fail with `sha256 mismatch`
  while the unit job stays green. The test now reads the file each stanza names
  and compares its sha256, so the index is proven to describe the artifact in
  the same directory.

### ci: release on the gateway's dispatch instead of only on a hand-cut tag

`release.yml` could only publish packages for a tag created by hand, so a gateway
release sat un-packaged until somebody ran `./scripts/release.sh`. A release user
could already install from the gateway's own binaries, with no `.ipk` for it.

`.github/workflows/gateway-release.yml` answers the gateway's
`repository_dispatch: gateway-release` (sent once that release's assets are up)
and runs the same script a maintainer runs: `./scripts/release.sh --yes <tag>`,
which bumps `VERSION` (and `version.json` on a stable tag only), folds the
pending fragments, commits, tags, and pushes branch-then-tag. The tag push cannot
start `release.yml` — a `GITHUB_TOKEN` push creates no workflow run — so the
build is dispatched explicitly on the new tag.

What it refuses, and why:

- a dispatch with no tag, a malformed tag, or a `channel` that disagrees with the
  tag, because publishing the other channel under one tag makes the updater's
  channel filter read the release backwards;
- a tag older than `VERSION`, so a slow or retried dispatch cannot move the feed
  backwards;
- a gateway release missing either packaged binary, because the packages name
  `v$(VERSION)` assets and would 404 on install;
- an already-published release, because a rerun would overwrite its assets with
  a partial set.

`release.sh` remains the only writer of `VERSION`/`version.json` and the only
creator of a release tag; AGENTS.md §2 now says so explicitly for the CI path.

### An empty submission now clears `trusted_proxies` and `backup_time` on the LuCI page

The LuCI form could not clear `trusted_proxies` or `backup_time`: both write
guards returned on an empty submission, so the previously stored value
survived every Save and removing a proxy range meant a `uci delete` on the
CLI behind a field that showed the range as gone. An empty submission now
deletes the option through the platform's own delete path
(`AbstractValue.remove` -> `uci delete`), so an operator who empties the
field and saves clears it - while `jwt_secret` still keeps what is stored,
because a password input submits empty on every Save and the secret is
generated once at install. A refused entry still changes nothing.

The shell harness's CBI stub now models the UCI option itself, because a
guard that returns on an empty submission and one that deletes it both store
nothing: four new cases prove the stored value is gone after an empty
submission (and after the no-value write), and that a refusal leaves the
stored list in place. `docs/OPENWRT.md` names the contract.

## Fixed

- `do_restore` removed the live database's `-wal` before the copies that can fail,
  so a restore that ran out of disk space aborted under `set -e` with committed
  transactions already deleted, no failure message, and the service left down. The
  incoming file is staged to `.tmp` first and the `-wal`/`-shm` are removed only
  after it lands and the rollback is recorded. The rollback copy is guarded too,
  and now carries the WAL that sat beside it — undoing a restore used to hand back
  a database whose uncheckpointed writes were already lost.

## Fixed

- `release.yml` downloaded the per-release artifacts with `merge-multiple: true`,
  which extracts their contents flat into `ipk-packages/`. The collector walks
  `ipk-packages/<artifact>/<arch>/`, found 0 `.ipk`, and exited 1 — so the publish
  step never ran and no `v*` tag shipped a package. The flag is removed, so each
  artifact lands in its own directory at the depth the collector reads.

## Fixed

- The shell harness's LuCI CBI cases skipped in CI because the job that runs them
  installed no Lua interpreter, leaving the LuCI page pinned only by a string
  grep — which cannot see a syntax error. The job now installs `lua5.1`, so the
  15 CBI cases parse the shipped `main.lua` on every run. A stray paren that
  makes the page 500 on open now fails the build instead of shipping.

### `trusted_proxies` accepts the IPv6 and bare forms the docs promise

The LuCI write guard matched only an IPv4 CIDR, so `fd00::/8`, `::1`,
`2001:db8::/32`, a bare address and a list with a space after the comma
were dropped with no write and no error, while the docs promise a bare
address is read as `/32` or `/128`. The page now accepts an IPv4 or IPv6
CIDR and a bare address, normalises the list, and refuses anything else
with an error beside the field instead of a silent empty save.

The packaged CBI tree also failed to parse — `main.lua:212` closed
`translate()` with an unbalanced paren, so the whole page 500d on every
open. Fixed in the same change; the shell harness loads the shipped
`main.lua` against a stub CBI environment, so the spellings the docs
promise are asserted against what the form actually stores.

### An empty boolean option keeps its default instead of taking the wrong branch

`start_service` decided what the service does from `enabled`, `healthcheck` and
`auto_update` with arithmetic tests (`-ne 1`, `-eq 1`) over an unvalidated read,
so an empty operand failed the test and took the branch: an operator who blanked
`enabled` got a started service, and a box that never touched `healthcheck` lost
the once-a-minute probe it is installed with by default — the opposite of what
the absent option means. Each read is now guarded with the `case ''|*[!0-9]*`
shape `port`, `mem_limit`, `nofile_limit` and `auto_update_interval_hours`
already carry, so absent, empty and non-boolean all answer the option's own
default and no shell error reaches the service start. The shell harness's
`config_get` stub can now express an option that is present and empty, and seven
cases assert the default holds for all three options.

## Fixed

- The cron-absent warning tested a glob inside `[ -e /etc/rc.d/*cron* ]`, so a
  box whose cron carries two rc.d links (the `S` start link and the `K` stop
  link) made busybox `[` reject the expanded extra word and the warning fire on
  a box whose cron works. The check now expands the glob once with `set --` and
  tests the first match, so a false "no cron is running" no longer trains the
  operator to ignore a real one.

### Fixed

- fix(healthcheck): bracket an IPv6 literal in the probe URL. An IPv6 bind
  (`host='::1'`, `host='2001:db8::1'`) survived the host guard and then built
  `http://$host:$port/health`, which busybox `wget` parses as one bad address
  (`wget: bad address '2001:db8::1:20130'`) — so every probe failed and the
  watchdog restarted a healthy gateway every `healthcheck_threshold` minutes
  forever. The literal is now bracketed (`http://[$host]:$port/health`), the
  form busybox parses; the shell harness asserts the bracketed URL reaches
  `wget` for `::1` and `2001:db8::1`.

## Fixed

- The VM suite's `/health` poll printed `WAITED=<n>` on every path and the check
  only looked for that token, so a guest where the package installed but the
  gateway never served its port passed the required job's central assertion. The
  loop now records whether the poll succeeded (`OK=0|1`) and the check asserts
  `OK=1`, keeping the wait in the output for the slow-boot case.

## Changed

- `VERSION` tracks upstream `v1.9.18-exp.11`, so every build and every package
  name the release the gateway actually published. `version.json` stays on
  stable 1.9.17: that manifest is polled on the stable channel, and naming an
  experimental build there offers it to every install.

## Fixed

- `restore` wrote the rollback to the fixed name `<db>.before-restore`, so a
  second restore overwrote it with the second restore's previous state and the
  way back to the database the first restore had replaced was gone. The rollback
  now rotates: `.before-restore` holds the undo of the last restore,
  `.before-restore.1` the one before it, and older generations are dropped.

## Changed

- `tools/ipkbuild` gzipped the main package's ~50 MB payload once per
  architecture name, although the payload is the same bytes for every name that
  points at one binary. The tarball is now memoised per binary path and reused;
  a four-arch build does one gzip per distinct binary. Measured on this host:
  the tool's own CPU for a four-arch build fell from 1.06 s to 0.76 s, and the
  produced artifacts are byte-identical.

## Fixed

- `scripts/openwrt-kiri-test.sh` picked the first glob match for the packages it
  installs, so a `dist` directory holding two builds installed — and reported
  PASS for — the older one. It now picks the newest package of each shape and
  refuses to run when that package's version does not match `VERSION`, naming
  the mismatch instead of testing a stale artifact.

## Fixed

- The always-on unit job ran only the packages its step named by hand, so a Go
  package added to this repo later carried tests no job ran — the author who
  ran the one package they touched never learned it was uncovered. The step now
  runs `go test ./...`.

## Fixed

- The init script answered `status` from its own `status()` function, which
  rc.common never reaches on 21.02+ — it checks for a `status_service` hook and
  otherwise calls procd's `_procd_status`, which answers `running` for any
  instance ubus still knows, including one whose process has exited. The
  function is now named `status_service`, with `status` kept as the verb route
  for the releases whose rc.common has no hook. The healthcheck's stop-gate
  reads the same verdict, so a false `running` used to mean a restart in the
  middle of a backup copy.

## Fixed

- `cron_set` removed any crontab line *containing* a helper's path, so an
  operator line that merely named a helper (`0 4 * * *
  /usr/bin/9router-go-backup --verify`, a pipe to `logger`) was deleted with our
  entry. Package-owned entries now carry a `# 9router-go:<owner>` tag and
  removal matches the tag (plus a byte-equal legacy line, so upgrades retire
  the untagged entries already installed).

## Fixed

- Postinst appended a custom `data_dir` to `/etc/sysupgrade.conf` but never
  reconciled it. Moving `data_dir` — to another mount, or back to the default —
  left the old pair in the file forever: the live pair was either never
  appended or sat beside a path that holds nothing, and the keep list stopped
  describing the box. The pair this package added is now recorded in
  `/etc/9router-go/sysupgrade-data-dir` and reconciled on every install;
  hand-written lines are never touched, and a default `data_dir` removes both
  the pair and the record.

## fix(backup): two overlapping backups corrupt each other's output (Closes #36)

The cron job, the LuCI **Backup now** button and a manual `save` all reach
`copy_state` with no lock, so two runs on one target write the same file while
one deletes the other's carried `-wal` — a committed transaction dropped from
the backup that reported success. An atomic `mkdir` lock records its holder's
pid and is released on exit; a stale holder is stolen, so the router never needs
a lock removed by hand. Harness 141→143, RED on the unpatched script.

## fix(backup): a failed copy leaves a 0-byte backup that prune counts and restore accepts (Closes #35)

A copy that fails part-way left `data-<stamp>.sqlite` at zero bytes — the exact
name a good copy has — so `do_prune` counted it against `backup_keep` while the
disk stayed full, and `restore` accepted it and reported success over a
truncated database. The copy now goes to a sibling temp name and is moved into
place only on success, the way postinst stages the runtime binary. Harness grew
to 141; RED leaves the partial file, GREEN leaves nothing.

## fix(backup): a re-save leaves the previous media archive beside the new database (Closes #32)

`restore` extracts `<in>.uploads.tar` beside whatever database it just wrote,
so an archive left by an earlier save restores media the operator has since
deleted. A save whose uploads directory is empty (or whose `tar` is missing)
now removes the previous archive — the same rule the `-wal` sibling already
followed. Harness case beside it; RED on the unpatched script.

## Fixed

- `9router-go-backup` read `data_dir` under `set -e` with the default on the
  *next* line, so a failing `uci -q get` aborted at the assignment and `save`,
  `scheduled`, `restore` and `list` all exited 1 with no output and wrote
  nothing. The default is now on the read itself, the same shape the healthcheck
  already uses.

## fix(luci): an untouched Save no longer blanks the session secret

The LuCI page's `jwt_secret` field is a CBI password input, so an untouched
Save submitted empty and the base write stored the empty value over the secret
postinst generated — signing out every dashboard session, and repeatedly, on
every restart. The field's write now keeps the stored value when the
submission is empty; typing a value still replaces it.

## fix(release): the publish step cannot find a single `.ipk`, so every tag push ships none

The merged build artifact is two levels deep (`ipk-packages/<release>/<arch>/`),
and the "Collect the release assets" step globbed one level up — collecting
release directories that hold no `.ipk`, failing under `set -euo pipefail`,
and ending every `v*` tag push red with no release assets. `v1.9.17` and
`v1.9.18-exp.6` both ran this path.

`scripts/collect-ipk-assets.sh` walks the real depth, asserts it before
copying, and the workflow calls it. Go tests drive the script against both
layouts; RED proven by removing the script.

## fix(postinst): warn when no sysupgrade.conf can record a custom data_dir

A custom `data_dir` is named to sysupgrade through `/etc/sysupgrade.conf`
(the keep.d drop-in is static). Install was silent when that file was
absent, so a minimal image looked fine and the next "keep settings" flash
discarded the database. postinst now warns — logger line plus an echo with
the two lines to add — and logs the already-recorded case. Harness: 115/115
with a RED-proven case for the no-file branch.

### Rotate the dashboard session secret from the LuCI page

`jwt_secret` is the one option `/etc/config/9router-go` ships that the LuCI
form never exposed, so an operator who believed the secret leaked had to
reach for a shell and a `uci set` command to replace it. The page now
carries it as a masked field; replacing it signs out every open session,
which is the point of offering it.

The ipkbuild suite reads the option list from the config the gateway
package ships and fails when any option has no form field, so the next
option added without a field fails the build instead of silently living
in the config file only.

### A "Backup now" button on the LuCI page

An operator who never opens a shell had no backup at all: the page could
start/stop/restart the gateway but never trigger `9router-go-backup`, so
every backup meant SSHing in first.

- The status template posts `action=backup` to the page's existing leaf
  endpoint; the controller runs `/usr/bin/9router-go-backup save` through
  it and answers with the JSON shape the other buttons already consume,
  carrying the helper's own output (the saved path, or the failure
  message) next to the status badge.
- The ACL grants `exec` on `/usr/bin/9router-go-backup`, so rpcd allows
  the command from the page.
- UI-visible only: the device behaviour is unchanged —
  `9router-go-backup save` is the existing code path, shell-harness
  covered.

### ipkbuild names the real runtime-copy path

The package docstring said postinst copies the binary to
`/opt/9router-go/bin`. The real target is `$data_dir/bin` — `postinst:68`
and the wrapper's `:34` carry it, and `docs/OPENWRT.md` names
`/opt/9router/bin`. The stale path appears nowhere else in the tree, and a
maintainer reading the one tool that owns every artifact seeded the wrong
path from the comment explaining its layout. Names the two files that
carry the real path so the next reader lands on them.

### An unbindable port no longer respawn-loops the service

`start_service` passed `9router-go.main.port` to the gateway verbatim: a
non-numeric or out-of-range value became a procd respawn loop whose only
trace was a logd line nobody read, and the health check — which already
clamped its own copy of the option for the probe URL — probed a different
port than the service tried to bind. The port is now clamped to `20130`
with a logger line when it is not a number or falls outside `1-65535`,
the way `mem_limit` and `nofile_limit` already are, so the probe and the
service can never disagree. A valid port passes through untouched, the
ceiling included.

### `AUTO_UPDATE_INTERVAL_HOURS` reaches the gateway

The gateway reads `AUTO_UPDATE_INTERVAL_HOURS` to set how often its
background GitHub check runs, and falls back to its own interval when the
value is absent, zero or not a whole number. The package exported
`AUTO_UPDATE` but never the interval, so the check cadence was not
operator-controllable at all.

`auto_update_interval_hours` (numeric, default `0`) now ships in
`9router-go.config` and the init script's reads, and is documented in
`docs/OPENWRT.md`. It is exported only when it is a positive number: `0`
leaves the gateway's own interval in place, and a value that is not a whole
number — `daily`, `1.5`, an empty option — is ignored the same way, so an
operator typo never reaches the runtime.

### `TRUST_PROXY` and `TRUSTED_PROXIES` reach the gateway

The gateway resolves the client IP from `X-Forwarded-For` / `X-Real-IP`
only when one of the two is in its environment, and the package exported
neither — an operator putting the dashboard behind a LAN reverse proxy
had no way to make the gateway see the real client IP. Two options now
ship in `9router-go.config` and the init script's reads, documented in
`docs/OPENWRT.md`.

`trust_proxy` (bool, default 0) exports `TRUST_PROXY=true` and trusts the
proxy ranges the gateway knows. `trusted_proxies` (string, default empty)
exports a comma-separated CIDR list for a proxy outside those ranges, and
wins when both are set. Each is exported only when set, so an empty
option leaves the gateway's own default in place.

Trusted proxy headers let a caller claim any client IP — that is how the
login-attempt bucket and the client-IP log get spoofed — so the default
is off and enabling it stays an operator decision, as the config comment
and the docs both state.

### postinst and prerm now covered by the shell harness

`scripts/openwrt-shell-harness.py` drove only the init body, the healthcheck,
`9router-go-backup` and `9router-go-feed`. The install-time runtime copy, the
version gate that decides when to replace it and the `sysupgrade.conf` append
were reached by nothing but the ~25-minute VM/kiri suites, so an idempotency
regression in either script shipped and was found on hardware.

Sixteen new cases drive the packaged text of both scripts with their absolute
paths retargeted into the harness temp dir: the first install writes the runtime
copy and records the version, a second install with the same version does not
rewrite it, a differing recorded version does, a non-default `data_dir` is
appended to `/etc/sysupgrade.conf` exactly once, `prerm upgrade` exits early and
leaves user state alone, a real `prerm` removes the cron entry and the LAN
firewall rule through the init script while keeping the database, and both
scripts exit early under `IPKG_INSTROOT`.

### `LOG_FILE` and `LOG_FORMAT` reach the gateway

The gateway reads `LOG_FILE` (its own log file) and `LOG_FORMAT`
(`text` or `json`), but the package exported neither — the only log
destination was the process's stdout, which procd pipes into logd. Both
options now ship in `9router-go.config` and the init script's reads, and
are documented in `docs/OPENWRT.md`.

`LOG_FILE` is exported only when non-empty; `LOG_FORMAT` is passed
through only when it names a format the gateway has, so a typo reads
like an absent option. Both default to stdout, so an operator who never
asked for a file gets none — and the docs name `/tmp` first, because a
path on flash is a wear decision.

### Upstream dropped the OpenWrt tree; this repo is the sole owner

`AGENTS.md` claimed the packaged scripts were byte-identical to upstream
`main` and told contributors to upstream their fixes. Upstream deleted that
tree in #1776 — `origin/main` has no `openwrt/` path at all. §3 now states
this repo owns every packaged script, names the two deliberate divergences
from `a44b7164^` (the dead-feed default in `9router-go-feed`, the
release-page error in `postinst`) so they are not restored as drift, and
replaces the upstreaming rule with "name the script you changed and why".
Docs only; no gate moves.

### Scheduled database backups with retention

The database on a router holds every provider connection, combo and API
key, and `9router-go-backup save` existed — but only ran when an operator
remembered it before a flash. `9router-go-backup scheduled` writes a
timestamped copy on a cron schedule and prunes it:

- `backup_schedule` (`off` by default, `daily`, `weekly`), `backup_time`
  (`HH:MM`, a malformed value falls back to `03:30`) and `backup_keep`
  (newest N, clamped to at least one) in `/etc/config/9router-go`.
- The init script owns the cron entry beside the health-check one:
  `sync_backup_cron <0|1>` rewrites the line instead of appending, and
  `prerm` removes it. The two cron owners share one write path, so the
  duplicate-entry bug the health check once had cannot come back.
- The scheduled copy goes through the same stop / carry-the-`-wal` /
  archive-the-uploads path `save` uses; the manual save target is never
  pruned.
- Off by default, because a router's flash is finite.

### The health check stops restarting a gateway that is still coming up

A gateway that needs minutes to answer `/health` after a restart — a large
database replay, a provider that stalls during start — was restarted every
`healthcheck_threshold` minutes forever: each restart cleared the failure
counter, the next run of probes failed again, and the watchdog never gave the
process the time it asked for.

- New UCI option `healthcheck_backoff` (minutes, `0` = off, the default). The
  restart that reaches `healthcheck_threshold` writes the expiry epoch into
  `/var/run/9router-go-healthcheck.backoff`, beside the failure counter, and
  every run before it exits `0` quietly without probing.
- A probe that succeeds clears the marker, so a gateway that came up early is
  monitored again from the next minute.
- A non-numeric value is ignored, exactly as `healthcheck_threshold` and
  `healthcheck_timeout` already are.
- `9router-go.config` carries the commented default, the LuCI page has the
  field beside the other two health-check options, and `docs/OPENWRT.md`
  documents the behaviour.
- Five shell-harness cases drive the real script: the window suppresses the
  probe, the probe resumes once it passes, a successful probe clears the
  marker, a malformed value is ignored, and a watchdog restart arms the
  window. Four of the five fail on the pre-change script.

### A failed OpenWrt VM run is diagnosable from the run page

A red VM job ended at the suite's own `[FAIL]` line plus the last 4000 serial
characters — rarely where the guest broke — and QEMU's stderr never reached the
log at all, so explaining a red run meant re-running a 25-minute boot locally.

- The boot step tees each image's suite output to `vm-test-<release>.log`, and
  `openwrt-vm-test.py` already keeps QEMU's stderr under `/tmp/vm-9router-go/`;
  a failure-only `upload-artifact` step now attaches both as
  `vm-test-diagnostics` on the run's Artifacts section.
- The upload warns rather than errors on a missing file, so a job that failed
  before the VM boot still fails for its real reason, and a skipped job stays
  green.

### `.ipk` archives are reproducible

Two builds of the same tag used to differ byte for byte, so a published release asset could not be re-verified against a local rebuild of that tag, a feed consumer could not cache a `.ipk`, and `diff` between a CI build and a local build reported the build host rather than the package.

- Every tar header the tool writes now goes through one `tarHeader()` function: a fixed `ModTime`, uid/gid 0, and empty `Uname`/`Gname`.
- `ModTime` honours `SOURCE_DATE_EPOCH` when it is set and falls back to Unix 0 otherwise, so a build under reproducible-builds tooling agrees with a rebuild under the same pin.
- Archive members are written in name order, so entry order no longer encodes the order the caller happened to build the list in.
- Package content, the package layout, the `.ipk` container, and the `Packages` index format are unchanged.
- `TestIpkIsReproducible` builds the same package twice with different input mtimes, a different member order, and a different epoch, and asserts the resulting byte streams.

### A feed URL with no scheme is refused, not written into the conf

`9router-go-feed add` accepted any string as the feed base and wrote it into
`/etc/opkg/customfeeds.conf` verbatim. A base with no scheme
(`github.com/x/y`, `feed.example.com/9router`) produced a `src/gz` line opkg
cannot fetch, and the operator's next `opkg update` failed with a fetch error
that named neither the bad line nor the expected form. PR #7 removed the dead
default URL, so a hand-typed base is the only path into `add` and it was
never validated.

- `do_add` now accepts only `http://` and `https://` bases, matched
  case-insensitively (URLs are pasted out of browsers), and refuses anything
  else before the conf file is touched — with a message that names the
  expected form and shows a correct example. An empty argument is still
  rejected as before.
- The https TLS-provider preflight fires for an uppercase scheme too.
- The shell harness pins it: a scheme-less base exits non-zero and writes
  nothing, `HTTPS://feed.invalid` registers, and the no-URL case still names
  the release page.
- `docs/OPENWRT.md` documents the requirement where feed registration is
  described.

### Release assets are checksum-verified before packaging

`make ipk-bins` used to package whatever bytes `curl` wrote. `curl -fsSL`
fails on an HTTP error, not on a truncated body, so a partial download passed
the fetch, was made executable, and shipped a binary that died at exec with
no build error. The build now fetches the release's `SHA256SUMS.txt` and calls
`scripts/verify-release-checksums.sh` per asset; a mismatch names both sums
and fails the build.

The same check fixes the stale-cache bug behind it: the download cache is
keyed on the asset name only, so bumping `VERSION` repackaged the previous
release's cached binary under the new version's name. A cached copy that
fails verification is refetched once and then fails the build.

### `log_level` now reaches the gateway

`9router-go.init` exported `LOG_LEVEL="$log_level"` without ever reading the
option, so every start passed an empty value and the gateway kept its built-in
default: the setting documented in `9router-go.config`, `docs/OPENWRT.md` and
the LuCI page did nothing. The init script now reads
`9router-go.main.log_level` and guards the export on a non-empty value, matching
how `host` and `jwt_secret` are exported.

Two new shell-harness cases drive the real script text: a non-empty level
reaches procd as `env LOG_LEVEL=<level>`, and an empty option exports nothing
while the start still exits 0.

### One issue while a stable or experimental release is not packaged

`.github/workflows/watch-upstream.yml` runs daily and keeps a single tracker
issue, edited in place, while this repository is behind on either channel:

- **stable** — the newest non-prerelease upstream tag compared with
  `version.json`, the stable channel. A prerelease never goes there; CI refuses
  it.
- **experimental** — the newest `-exp.N` upstream tag compared with `VERSION`,
  which names the release the packages are built from.

The issue is closed when both channels are current, so it exists only while
there is something to package. Each release is listed only after
`9router-go-linux-amd64` and `9router-go-linux-arm64` were fetched and confirmed
64-bit ELF: upstream announces a release before every asset has finished
uploading, and an issue naming a version `make ipk-bins` cannot fetch is worse
than none.

The watcher never writes `VERSION` or `version.json`, never tags and never
publishes — `scripts/release.sh` remains the only release path.
`bash scripts/upstream-release-check.sh --dry-run` prints what it would file.

### README describes the `Packages` index, not a published feed

The opening paragraph called the generated index "the opkg feed index", which
reads as a feed this repository publishes. No public feed exists; the build
writes `Packages` and `Packages.gz` for operators who host their own.

### Packages are built only for architectures their binary can run on

`make ipk` mapped the 32-bit OpenWrt names `arm_cortex-a7_neon-vfpv4`,
`arm_cortex-a9_vfpv3` and `arm_cortex-a9_vfpv3-d16` onto the `linux-arm64`
release asset. `opkg` compares only the package's `Architecture` field, so it
installed the package on those routers and the gateway then died at exec with
`Exec format error` — an install that could never start.

- `IPK_ARCHES` now lists only the architectures a published 64-bit asset
  serves: `x86_64` and the `aarch64_*` names. The 32-bit `arm_cortex-*` names
  return when upstream publishes a 32-bit ARM asset (`linux-arm`); there is
  none today.
- `tools/ipkbuild` reads the ELF header of every payload and refuses a
  class/machine mismatch with the architecture it is packaged under, so a
  32-bit name can never silently pick up a 64-bit binary again.
  `TestRefusesPayloadForTheWrongArchitecture` pins both directions.
- `docs/OPENWRT.md` and `docs/RELEASE-ASSETS.md` stop advertising the names
  this tree cannot build (`arm_cortex-*`, `i386_pentium4`), and point those
  devices at upstream's release page, which carries native 32-bit `.ipk` files
  packaged by upstream itself.

### The dead public feed is no longer advertised

The GitHub Pages feed this repo pointed operators at
(`luqman-v1.github.io/9router-go/openwrt`) answers 404 — no feed is
published — so a documented install ended at an `opkg update` fetch error
that named neither the dead URL nor the working path.

- `9router-go-feed add` now requires a URL (argument or `FEED_BASE`) and
  prints the release-page path when none is given, instead of registering
  a feed that fails the next `opkg update`. The explicit-URL form the VM
  suite uses is unchanged.
- `postinst` prints the release-page update path instead of
  `Feed : 9router-go-feed add (enables "opkg upgrade")`.
- The Makefile's `IPK_BASE_URL` default is empty (relative `Filename`
  entries, what a local `make ipk` serves) instead of the dead URL; the
  release workflow already passes the release download URL.
- `docs/OPENWRT.md` install and update sections lead with the release
  page and describe `9router-go-feed` as the self-served-feed path.

- **`scripts/python` no longer recurses when `scripts/` is on `PATH`.** The
  launcher's candidate list contains `python`, and the launcher itself is named
  `python`, so with `scripts/` on `PATH` the probe resolved that candidate back
  to the launcher and `exec`'d it: no interpreter was ever run and the process
  never terminated — a hang, not a failure. It now skips a candidate whose
  directory and name match the script before probing it, so the honouring
  `PATH` form terminates: `py` is found and used, and a machine with no working
  interpreter exits 127 with the install message instead of hanging. Found by
  running the pre-fix script with `PYTHON` pointing at the launcher itself:
  exit 124 (timeout) before, 127 after. The harness docstring no longer advises
  calling `python3` after putting `scripts/` on `PATH`, which was the broken
  form.

### Repository moved to the 9router-go organisation

The repository moved from `github.com/helmiau/9router-go-openwrt` to
`github.com/9router-go/openwrt`. The Go module path is now
`github.com/9router-go/openwrt`, which `cmd/changelog-merge/main.go` imports,
so the module line and that one import path change together — a rename of one
without the other would not compile.

The identity lines in `AGENTS.md`, the `README.md` title and the release URL
printed by `scripts/release.sh` now name the new repository. GitHub redirects
the old URL, so existing clones and workflows keep working; nothing in the
packaging, the ipk layout or the tests changed.

### Python launcher that works on Windows

Every Python call site went through `python3` by name. On Windows that name
resolves to the Microsoft Store app-execution stub, which is on PATH but exits
9009 without running anything, so the shell harness, the QEMU VM suite and the
documented local commands all failed on a machine with two working interpreters
installed. The wrapper therefore adds `scripts/python`, which runs `-V` on
`$PYTHON`, `python3`, `python` and `py` and `exec`s the first candidate that
actually answers.

The `.github/workflows/openwrt-vm-test.yml` harness and QEMU steps, both Python
docstrings, `AGENTS.md`, `README.md` and `docs/OPENWRT.md` now call
`scripts/python <suite>` instead of `python3 <suite>`. Behaviour is unchanged:
a machine where `python3` already works takes exactly the same path as before,
with one extra `-V` probe.

No interpreter at all now fails closed with a message naming what to install,
instead of the Store stub's unrelated prompt.

`__pycache__/` and `*.pyc` are ignored: importing the suites leaves them behind
and they showed up as untracked output on every verification run.

All notable changes to this repository are recorded here. Entries are written
as per-PR fragments under `.changes/` and folded into this file once, at release
time, by `make changelog-merge TAG=v<version>` — see
[.changes/README.md](.changes/README.md) for why.

The version line is the **gateway release** each packaging change targets, not a
version of this repository: `VERSION` and `version.json` name the
`luqman-v1/9router-go` tag whose binaries the packages ship.

## [v1.9.17] - 2026-12-02

### Build every OpenWrt release, not one arch list
The build assumed one architecture list for every release. OpenWrt renamed the
mvebu/cortexa9 target at 19.07: 18.06 reports `arm_cortex-a9_vfpv3`, 19.07 and
later report `arm_cortex-a9_vfpv3-d16`, and `opkg` matches `Architecture`
exactly. The old list carried only the 18.06 name, so a package for that target
could not install on anything newer.

`IPK_ARCHES` now derives from `OPENWRT_VERSION`: 18.06 gets the old name, every
later release the new one, and a build with no version emits both.
`make ipk-all` builds every release in `OPENWRT_VERSIONS` (18.06.9, 19.07.10,
21.02.7, 22.03.7, 23.05.6, 24.10.8) into `dist/ipk/<release>/`.

`.github/workflows/build-ipk.yml` runs one job per release, so the artifact for
each carries the arch set that release reports; `release.yml` merges them and the
shared arch directories collapse because the package bytes are identical there.
The kiri suite now defaults to all six releases, and 19.07.10 and 22.03.7 pass
the same install/health/reinstall/removal assertions as the rest.

### Build the packages in CI, test them locally with kiri
The packages were built only by hand. `.github/workflows/build-ipk.yml` now
builds one job per OpenWrt release on a push or PR to `main` (and on demand) and
uploads each release's tree as the `ipk-<release>` artifact, so a package can be
downloaded and
installed without a local Go toolchain. `release.yml` calls that same workflow
on a `v*` tag and attaches the result to the release, so the artifact a human
tests and the asset a release carries come from one build path.

`scripts/openwrt-kiri-test.sh` installs the built `.ipk` on real OpenWrt
userlands through [kiri](https://github.com/libracoder/kiri). procd is PID 1 in
the container, so the test covers postinst, the service start, `/health`, the
healthcheck cron line, a forced reinstall, the LuCI Lua tree and removal. It
runs 18.06.9, 19.07.10, 21.02.7, 22.03.7, 23.05.6 and 24.10.8 by default. 18.06
has no Docker Hub
rootfs image, so its official `-rootfs.tar.gz` is imported once; 25.12 and later
ship apk and are reported `SKIP` rather than failed.

No feed is published to GitHub Pages: the index is built and shipped with the
packages, and the packaged `9router-go-feed` helper still registers the upstream
feed.

The first CI run exposed a defect in the QEMU job's image cache: `actions/cache`
saved each image *after* the test had written to it, so the next run restored a
guest with the package already installed and its fresh-install assertions
failed. The boot now passes `-snapshot` (QEMU writes to a temporary overlay) and
the cache key is bumped to drop the polluted entries.

### The download cache is keyed on the asset, not the architecture

`ipk-bins` wrote each download to `dist/ipk-bin/<openwrt-arch>` and passed the
same string to `tools/ipkbuild` as the binary to pack. That worked while one
architecture mapped to one file; it breaks the moment two names share a binary,
which is what the corrected `IPK_ARCHES` default does — `aarch64_generic`,
`aarch64_cortex-a53` and `aarch64_cortex-a72` all name `linux-arm64`.

The failure named the file but not the cause:

```
ipkbuild: read binary linux-amd64: open linux-amd64: no such file or directory
```

`make ipk` looks for the value it was given, while the download had been written
under one architecture name.

The cache is now keyed on the asset name (`dist/ipk-bin/linux-amd64`,
`dist/ipk-bin/linux-arm64`), so one binary is downloaded once however many
architecture names point at it, and `IPK_ARCH_ARGS` rewrites the list
`tools/ipkbuild` receives to the real path of each file. A local path passed in
`IPK_ARCHES` already names its file and is passed through unchanged.

Verified: `x86_64=linux-amd64` plus three arm64 alias names produce four
packages from two downloads, and the arm64 packages contain an ARM aarch64
binary while the x86_64 one contains an x86-64 binary. The examples in
`docs/OPENWRT.md` and the CI job now pass `x86_64=linux-amd64`, not a path.

### A `#` inside a `make` recipe is executed, not a comment

The asset guard's explanation was written as `#` comment lines *inside* the
`ipk-bins` recipe. `make` hands every backslash-continued recipe line to the
shell verbatim, so those lines were executed: the build printed its own comment
as output and then failed on the first word. That is what the last CI run of
this PR showed (`# catch \`linux/amd64\` — a GOOS/GOARCH pair that has no asset …`
printed into the log, then exit 2).

The explanation now sits above the target, where `#` *is* a Makefile comment;
the guard's own error messages carry what an operator needs to see. The recipe
was audited for the same mistake elsewhere and is clean.

Guard re-verified against the real recipe text, 9 inputs: the three published
asset names and both accepted path forms pass; `linux/amd64`, `linux-arm`,
`linux-mipsle` and `linux/mipsle` are each rejected with the message naming the
asset-name-vs-`GOOS/GOARCH` contract.

### `ipk-bins` guard distinguishes an asset name from a path

The guard added in `3-release-asset-names.md` rejected
`x86_64=dist/ipk-bin/linux-amd64`, which is what the CI job passes. That was
correct to reject and my first explanation was wrong: I read it as a local path
override, but **nothing in this job builds that file.** This repository packages
a released binary and never compiles the gateway — the reason it exists as a
separate repository — so the value named a file that was never created, and the
fetch could only 404. The workflow's own comment claimed "the Makefile compiles
just the Go targets … one cross-build instead of four", which was false.

`ipk-bins` now sorts the value into three cases, with the reason in the message:

- `/*`, `dist/*`, `./*` → a local binary, which the caller must have built;
- `linux-amd64`, `linux-arm64`, `linux-amd64-noavx` → a published release asset;
- anything else with a slash → neither, and it says so;
- anything else → not a published asset, with the asset-name-vs-`GOOS/GOARCH`
  contract named.

The CI job passes `x86_64=linux-amd64`, the asset it actually downloads, and its
comment no longer describes a cross-build that never happens.

### `IPK_ARCHES` names release assets, not `GOOS/GOARCH` pairs

`IPK_ARCHES` mapped OpenWrt architecture names to values like `linux/amd64`, and
`make ipk-bins` puts that value straight into the release URL:

```
https://github.com/luqman-v1/9router-go/releases/download/v$(VERSION)/9router-go-<suffix>
```

There is no asset named `9router-go-linux/amd64`. Upstream publishes
`9router-go-linux-amd64`, `9router-go-linux-arm64` and
`9router-go-linux-amd64-noavx`, so every download 404'd — including the one in
the default list, which is why this only surfaced on the first CI run of a PR
branch and not in a maintainer's local build.

Two defaults were also unbuildable and are gone: `linux/arm` has no release asset
at all, and `linux/mipsle` cannot exist, because the database driver is pure Go
and ships no mips/mipsle port (documented in `docs/OPENWRT.md`, *Architectures*).
A target whose asset is missing fails the whole `make ipk` run rather than
skipping one package, so neither could be advertised here.

`ipk-bins` now refuses a suffix that is not one of the three published asset
names, naming the contract instead of leaving a 404 to be interpreted.

**`docs/RELEASE-ASSETS.md` (new)** records the fetchable list with the command
that re-verifies it against a tag, and
`TestReleaseAssetNamesDocumentsTheContract` fails if a `GOOS/GOARCH`-shaped
suffix is reintroduced or the list stops naming the two assets the default build
downloads. It reads a file rather than the network, because a packaging PR's CI
must not depend on upstream being reachable.

Verified: all three suffixes return HTTP 200 for the pinned `1.9.18-exp.6`, and
`go test ./...` is green.

### `make` reads the `VERSION` file before `git describe`

`VERSION` was `?= $(shell git describe --tags --always)`, so on a checkout
without a tag — a pull request branch, a fresh clone — Makefile degraded to the
**commit SHA** and `make ipk-bins` turned that value straight into a release URL:

```
https://github.com/luqman-v1/9router-go/releases/download/v$(VERSION)/9router-go-<goos>-<goarch>
```

A SHA there is a 404 that names neither the wrong file nor the fetch it came
from, which is how it read on the first run of this PR:
`failed to download v66b9010 for dist/ipk-bin/linux-amd64`.

The precedence is now the deliberate order the `VERSION` file was added for:
the file wins, `git describe` is the fallback for a tree without one, and
`VERSION=` on the command line still overrides both to reproduce an older
release. `ipk-bins` also refuses a value containing `/`, `:` or whitespace, and
refuses one that looks like a SHA on a tree with no `VERSION` file, naming the
404 instead of leaving the reader to guess.

Verified on this PR branch: `VERSION` resolves to `1.9.18-exp.6` (pinned), not
`00643a3` (the SHA that failed), and
`releases/tags/v1.9.18-exp.6` exists upstream with the `9router-go-linux-amd64`
asset this build fetches.

### Versioning and changelog system, ported from upstream

- **`internal/changelogfrag/` (new).** The `.changes/` fragment model now has the
  code that defines it: `Assemble` renders `CHANGELOG.md` plus every pending
  fragment, newest-first by PR number compared **numerically** (`219` above
  `88`; a lexicographic sort puts `1000-` first and rewrites history); `Merge` /
  `ApplyMerge` fold pending fragments into `CHANGELOG.md` under `## [<tag>] - <date>`,
  drop the emptied `[Unreleased]` section, and empty the folder. Both files were
  verified against upstream's semantics, and the tests ported with them include
  the guards that exist because those exact bugs shipped: a quoted `## [Unreleased]`
  mention must not be mistaken for the section, a second release must not drop
  the `# Changelog` title, and a PR number must not sort lexicographically.
  `fragments_test.go` also reads this repository's own `.changes/` and fails on a
  duplicated entry, so a copy is caught in CI rather than in the release notes.
- **`cmd/changelog-merge/` + `make changelog-merge TAG=…` (new).** The only step
  besides `release.sh` that writes `CHANGELOG.md`. `--dry-run` previews without
  touching anything; verified end-to-end — a fragment is filed under the tag,
  `[Unreleased]` is dropped, `.changes/` is emptied with `README.md` kept, and a
  bracket-carrying or empty tag and an empty fragment folder each fail loudly
  instead of stamping a release heading.
- **`CHANGELOG.md` (new).** Written by `make changelog-merge` and nothing else.
  A `CHANGELOG.md` hunk in a PR diff is a violation: the reason a shared
  `## [Unreleased]` section is forbidden is that it is the most contested hunk in
  any repository, and GitHub's web merge button ignores `.gitattributes` merge
  drivers, so two PRs landing in the same window cannot merge it automatically.
  A per-PR fragment is a new unique file, so they never share a line.
- **`version.json` (new).** The newest **stable** gateway release on the stable
  channel, kept deliberately separate from `VERSION` (the release the packages
  name): `make ipk-bins` downloads `v$(VERSION)`, so a package and a feed entry
  always name a binary a user can actually fetch — which only holds while the
  two are in step.
- **`scripts/bump-version.sh`, `scripts/release.sh` (new), `make version`.** The
  single writers of the two version files and the one-command release path.
  An experimental bump moves `VERSION` only — that manifest is polled on the
  stable channel, so naming a pre-release there would offer it to every install.
  Both paths verified: `1.9.19-exp.1` left the manifest on `1.9.17`, a stable
  `1.9.20` moved both, and `release.sh --dry-run` refuses to proceed on
  uncommitted tracked changes, an existing tag, or a tag that does not exist
  upstream. `release.sh` runs `sed`, never `python3`: `command -v python3`
  succeeds on Windows for the Microsoft Store app-execution stub, which then
  exits non-zero without running anything and aborted the bump under `set -e`
  after `VERSION` had already been rewritten.
- **CI.** The scope step now also runs on `internal/changelogfrag/`,
  `cmd/changelog-merge/`, `version.json`, `scripts/bump-version.sh`,
  `scripts/release.sh`, `.changes/` and `CHANGELOG.md`. A `Check VERSION and
  version.json agree` step enforces both directions of the version gate: a stable
  `VERSION` must equal the manifest, and a prerelease must differ from it.
- **Docs.** `docs/OPENWRT.md` gains Versioning and Changelog sections; `AGENTS.md`
  §5 defines the two-version-file contract and the fragment rule, and the file
  map, landmine table and Definition of Done carry the new paths.

### Adopt upstream AGENTS.md rules; fix the red CI

- **`AGENTS.md` (new).** Manual for this repository, written from its own files
  rather than copied from upstream's: scope boundary (this repo *packages* the
  gateway, it never builds it), the 18.06 userspace floor, the
  binary/runtime-copy split, the `sysupgrade` keep set, a file-risk table,
  Golden Rules (MUST / MUST NOT), Definition of Done, a landmine table, and an
  explicit review checklist. It records which upstream sections apply
  (§4, §4.F, §4.G, §7, §8) and which do not (§1 references, §3 provider
  isolation, §5 Svelte, §6 dashboard/SPA).
- **`openwrt-vm-test.yml`: removed the web build.** The job ran
  `cd web && bun install --frozen-lockfile && bun run build`; there is no `web/`
  tree in this repository, so every run failed at that step (run #46780124765,
  `cd: web: No such file or directory`). The step was inherited from upstream's
  copy of the same workflow, which builds the gateway — this repo only packages
  its release artifacts. Added a fast `gofmt`/`go vet` gate before the
  25-minute VM boot so an unformatted or non-compiling `tools/ipkbuild` edit
  fails in seconds.
- **`openwrt/control.in`: restored the identity fields.** The file was empty, so
  both packages shipped with `readMetadata`'s defaults and the "no placeholder
  maintainer" guarantee `tools/ipkbuild` documents was not actually held.
  `TestControlIdentityFields` reads the shipped control file and fails if the
  fields are lost; verified failing with the template emptied and passing with
  it restored.
- **`VERSION` (new).** `docs/OPENWRT.md` and the workflow both read a `VERSION`
  file that did not exist in the tree, so a fresh clone could not run either
  documented command. It now carries the gateway release the packages name
  (`1.9.18-exp.6`, the current experimental pre-release; `make ipk-bins`
  downloads its `9router-go-linux-<arch>` assets).
- **`.changes/` + this note.** Adopted upstream's changelog-fragment model.
- **Docs.** `docs/OPENWRT.md` no longer documents `.github/workflows/
  opkg-feed.yml` or "the release workflow", which do not exist here; the local
  VM run command explains what `--version` means. `README.md` links `AGENTS.md`.
