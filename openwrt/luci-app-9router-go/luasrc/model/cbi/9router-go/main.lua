-- CBI form for the 9router-go UCI settings.
--
-- Same tree as the controller: Lua CBI, native on 18.06/19.07. Fields map
-- one-to-one onto /etc/config/9router-go, which the procd init script reads.
--
-- The status panel is a SimpleSection whose template is the htm file beside
-- this one. That is the 18.06-compatible way to put non-form content on the same
-- page: CBI renders it, the form's Apply still saves, and no second menu entry
-- is needed.

local m, s, o

m = Map("9router-go", translate("9router-go"),
	translate("AI API proxy gateway. Settings take effect after a restart."))

s = m:section(SimpleSection, translate("Status"))
s.template = "9router-go/overview"

s = m:section(NamedSection, "main", "config", translate("General"))
s.addremove = false

o = s:option(Flag, "enabled", translate("Enabled"),
	translate("Start the gateway when the router boots."))
o.default = "1"
o.rmempty = false

o = s:option(Value, "port", translate("Port"),
	translate("The dashboard is served from this port as well."))
o.datatype = "port"
o.placeholder = "20130"
o.rmempty = false

o = s:option(Value, "host", translate("Listen address"),
	translate("Leave empty to listen on every interface. 127.0.0.1 keeps the dashboard off the LAN."))
o.datatype = "string"
o.placeholder = translate("all interfaces")
-- What is accepted here is what the service exports. The platform's `host`
-- datatype is a generic validator this package does not own and cannot tune:
-- it knows nothing of the bind rule 9router-go.init and
-- 9router-go-healthcheck carry (whitespace, a path or an assignment
-- character, a host:port pair, a colon-spelled value that is not an address
-- at all) and nothing of RFC 4291's dotted-quad spelling of an address's low
-- 32 bits, which the runtime parses and binds. The helpers below are that
-- rule, ported: v6_group_count and is_ipv6_literal settle whether a
-- colon-spelled value is an address (a MAC's six hex groups and a truncated
-- address are not), and v6_expand_quad rewrites a trailing dotted quad to the
-- two hex groups it stands for, so one charset test and one literal test
-- judge both spellings - the same order the init script uses.
local function v6_group_count(part)
	if part == "" then
		return 0
	end
	local n = 0
	local rest = part
	while rest ~= "" do
		local head
		local colon = rest:find(":", 1, true)
		if colon then
			head = rest:sub(1, colon - 1)
			rest = rest:sub(colon + 1)
		else
			head = rest
			rest = ""
		end
		-- an empty group is what "::" leaves on either side of the run, and
		-- a group longer than four hex digits is the shape a MAC
		-- (aa:bb:cc:dd:ee:ff) or a truncated address (fe80:12:34) has
		if head == "" or #head > 4 then
			return nil
		end
		n = n + 1
	end
	return n
end

local function v6_octet_ok(octet)
	-- 0-255 with no leading zero, which is what Go's netip accepts of the
	-- octets in an address it parses
	if octet == "0" then
		return true
	end
	if not octet:match("^[1-9][0-9]?[0-9]?$") then
		return false
	end
	return tonumber(octet) <= 255
end

local function v4_quad_ok(addr)
	-- A dotted quad the runtime reads: four fields, each 0-255 with no
	-- leading zero, which is what Go's netip accepts of an IPv4 address.
	-- Every other digits-and-dots spelling is refused by the parser the
	-- gateway binds HOST with, and a lookup that then fails takes the
	-- gateway down on start.
	if addr == "" or addr:match("[^0-9.]") then
		return false
	end
	local n = 0
	for field in addr:gmatch("[^.]+") do
		if not v6_octet_ok(field) then
			return false
		end
		n = n + 1
	end
	return n == 4
end

local function v6_expand_quad(addr)
	if not addr:find(":", 1, true) then
		return addr
	end
	local tail = addr:match("^.*:([^:]*)$")
	if not tail:match("^%d+%.%d+%.%d+%.%d+$") then
		return addr
	end
	local o1, o2, o3, o4 = tail:match("^(%d+)%.(%d+)%.(%d+)%.(%d+)$")
	if not (v6_octet_ok(o1) and v6_octet_ok(o2)
		and v6_octet_ok(o3) and v6_octet_ok(o4)) then
		return addr
	end
	return addr:sub(1, #addr - #tail) .. ("%x:%x"):format(o1 * 256 + o2, o3 * 256 + o4)
end

local function is_ipv6_literal(addr)
	if addr:find(":::", 1, true) then
		return false
	end
	if addr:find("::", 1, true) then
		-- a second "::" run is not an address either
		if addr:find("::", addr:find("::", 1, true) + 2, true) then
			return false
		end
		local left = v6_group_count(addr:match("^(.-)::"))
		local right = v6_group_count(addr:match("::(.-)$"))
		if left == nil or right == nil then
			return false
		end
		return left + right <= 7
	end
	return v6_group_count(addr) == 8
end

local function parse_host(submitted)
	-- The service's own charset, the same allow-list: letters, digits,
	-- '.', '-' and ':' (an IPv6 literal's separator), everything else
	-- refused — the characters Go's own parsers read. A reject-list of
	-- whitespace, a path and an assignment character used to guard this
	-- field, so a value whose only sin was one byte outside the hostname
	-- set — a pasted 'user@192.168.1.1', a stray ';' — was stored here and
	-- then dropped by the service, the page showing an address the bind
	-- never used. That is the disagreement this field's guard prevents.
	if submitted:match("[^0-9A-Za-z.:-]") then
		-- A byte outside the set Go's parsers read is refused, and the
		-- message names the refusal for what it is: an underscore in a
		-- hostname is a legal DNS label the runtime resolves, so the
		-- operator has to be able to tell a refused legal hostname - which
		-- the service drops for a bind on every interface, the opposite of
		-- the LAN-restricted bind that was configured - from a value no
		-- parser would read at all.
		return nil, translate("Listen address is refused by the charset test: ") .. submitted
	end
	if submitted:find(":", 1, true) then
		local expanded = v6_expand_quad(submitted)
		if expanded:match("[^0-9a-fA-F:]") or not is_ipv6_literal(expanded) then
			return nil, translate("Listen address is not an address the gateway can bind: ") .. submitted
		end
	end
	-- A colon-free value the runtime reads as an address only when it is a
	-- canonical dotted quad: four fields, each 0-255 with no leading zero.
	-- Every other digits-and-dots spelling ('192.168.001.1',
	-- '192.168.1.999', '1.2.3.4.5', '192.168.1.') passes the charset test
	-- above, is refused by the parser the gateway binds with, and a lookup
	-- that then fails takes the gateway down on start - so the page must
	-- not store an address the bind never uses. A value carrying any other
	-- byte is a hostname the runtime resolves, and it is not this guard's
	-- to judge.
	if submitted:match("^[0-9.]+$") and not v4_quad_ok(submitted) then
		return nil, translate("Listen address is not an address the gateway can bind: ") .. submitted
	end
	return submitted
end

o.validate = function(self, value, section)
	local normalized, refused = parse_host(value)
	if refused then
		return nil, refused
	end
	return normalized or value
end

o.write = function(self, section, value)
	local submitted = value
	if submitted == nil then
		submitted = self:formvalue(section)
	end
	if submitted == nil then
		-- nothing was submitted at all, so the stored value stands
		return
	end
	if submitted == "" then
		-- An empty submission clears it: the service reads an absent host as
		-- its own default (every interface), so the field has to be able to
		-- delete what is stored - an operator who wants the default back
		-- empties the field and saves, instead of the page keeping an address
		-- it no longer shows.
		self:remove(section)
		return
	end
	local normalized, refused = parse_host(submitted)
	if refused or normalized == nil then
		return
	end
	Value.write(self, section, normalized)
end

o = s:option(Value, "data_dir", translate("Data directory"),
	translate("Writable storage for the database, downloaded cloudflared and the runtime binary."))
o.datatype = "string"
o.placeholder = "/opt/9router"
o.rmempty = false

-- Every consumer resolves this option verbatim, and only the empty string is
-- mapped to /opt/9router — the service's case below, postinst, prerm, the
-- backup helper and the launcher. The field accepted anything, so a relative
-- path ('opt/9router', 'data') stored, postinst's `mkdir -p` ran it relative
-- to '/', the keep-set pair named a path sysupgrade cannot use, and the page
-- showed a directory that means nothing. The host field beside it proves the
-- contract: the page refuses what the runtime cannot use.
local function parse_data_dir(value)
	if value == "" then
		-- The runtime's own spelling for the default directory, not a path.
		return ""
	end
	if not value:match("^/") or value:match("%s") then
		return nil, translate("Data directory must be an absolute path: ") .. value
	end
	return value
end

o.validate = function(self, value, section)
	local normalized, refused = parse_data_dir(value)
	if refused then
		return nil, refused
	end
	return normalized or value
end

o.write = function(self, section, value)
	local submitted = value
	if submitted == nil then
		submitted = self:formvalue(section)
	end
	if submitted == nil then
		-- nothing was submitted at all, so the stored value stands
		return
	end
	if submitted == "" then
		-- An empty submission clears it: every reader maps an empty or
		-- absent value to /opt/9router, so the field has to be able to
		-- reach that state instead of storing a path the operator
		-- did not ask for.
		self:remove(section)
		return
	end
	local normalized, refused = parse_data_dir(submitted)
	if refused or normalized == nil then
		return
	end
	Value.write(self, section, normalized)
end

-- One shared cap for the numeric fields whose readers clamp. The page's
-- uinteger datatype starts at 0 and stops nowhere, so every field below
-- stored a value the service then changed under it: the interval drops
-- anything above five digits back to 0, the limits clamp at 1048576,
-- backup_keep rewrites a seven-digit count to 7 (and a zero to 1), and the
-- threshold and timeout floor at 1. The page showed a saved number the
-- runtime never used. The cap is the largest value each reader accepts
-- unchanged, with the reader's floor where it has one, so what the page
-- stores is what the service reads — the same shape as parse_host and
-- parse_trusted_proxies above, and a refused value carries its message.
local function numeric_cap(max, floor)
	floor = floor or 0
	return function(self, value, section)
		if value:match("^%d+$") and tonumber(value) <= max
			and tonumber(value) >= floor then
			return value
		end
		return nil, translate("Value out of range: ") .. tostring(value)
	end
end

o = s:option(Flag, "auto_update", translate("Self-update"),
	translate("Let the gateway replace its own binary under the data directory. Leave off to update through opkg only."))
o = s:option(Value, "auto_update_interval_hours", translate("Self-update check interval (hours)"),
	translate("How often the gateway checks GitHub for a newer binary when self-update is on. 0 keeps the gateway's own interval."))
o.datatype = "uinteger"
o.placeholder = "0"
o:depends("auto_update", "1")
-- 9router-go.init drops a value longer than five digits back to 0, so the
-- page must not store one the export then ignores; 0 stays valid because
-- the runtime reads it as "the gateway's own interval".
o.validate = numeric_cap(99999)

o = s:option(Value, "initial_password", translate("Dashboard password"),
	translate("Password for the first dashboard login. Without it a fresh install refuses remote logins until the password is changed on the router itself. Stored in plain text in /etc/config; change it from the dashboard and clear this field afterwards."))
o.datatype = "string"
o.password = true
o.placeholder = translate("change on first login")

o = s:option(Flag, "healthcheck", translate("Health check"),
	translate("Probe /health once a minute and restart the gateway after a run of failures."))
o.default = "1"
o.rmempty = false

o = s:option(Value, "healthcheck_threshold", translate("Health check failures before restart"),
	translate("Consecutive failed probes before the gateway is restarted."))
o.datatype = "uinteger"
o.placeholder = "3"
o:depends("healthcheck", "1")
-- 9router-go-healthcheck rewrites anything above four digits to 3 and
-- anything below 1 to 3 (a zero restarts on the first failed probe).
o.validate = numeric_cap(9999, 1)

o = s:option(Value, "healthcheck_timeout", translate("Health check timeout (seconds)"),
	translate("How long a single probe may take before it counts as a failure."))
o.datatype = "uinteger"
o.placeholder = "5"
o:depends("healthcheck", "1")
-- The same script rewrites a five-digit timeout to 5 and floors at 1 (busybox
-- wget reads a zero deadline as no deadline at all).
o.validate = numeric_cap(99999, 1)

o = s:option(Value, "healthcheck_backoff", translate("Back off after a restart (minutes)"),
	translate("Minutes the probe stays quiet after it has restarted the gateway, so one that needs minutes to become healthy is not restarted again while it comes up. 0 probes from the next minute, as before."))
o.datatype = "uinteger"
o.placeholder = "0"
o:depends("healthcheck", "1")
-- 9router-go-healthcheck rewrites a value wider than six digits back to 0, so
-- the page must not store one the watchdog then ignores; 0 stays valid because
-- it is the documented default (probe from the next minute).
o.validate = numeric_cap(999999)

o = s:option(Flag, "open_lan", translate("Open LAN firewall"),
	translate("Allow the dashboard to be reached from the LAN. Disable this to keep it accessible only from the router itself."))
o.default = "0"

-- Scheduled database backups. off by default because a router's flash is
-- finite: one copy per day is a few hundred kilobytes, which is what
-- backup_keep bounds. The time is HH:MM and a malformed value falls back to
-- 03:30 rather than disabling the schedule.
o = s:option(ListValue, "backup_schedule", translate("Scheduled backups"))
o:value("off", translate("off"))
o:value("daily", translate("daily"))
o:value("weekly", translate("weekly"))
o.default = "off"
o.rmempty = false

o = s:option(Value, "backup_time", translate("Backup time (HH:MM)"),
	translate("When the scheduled copy runs. A value that is not HH:MM is refused here rather than stored, because the runtime rewrites it to 03:30 and the page would then show one time while cron ran another."))
o.datatype = "string"
o.placeholder = "03:30"
-- The runtime's fallback is the last line of defence, not the first: a form
-- that stores 24:00 and a runtime that silently runs 03:30 is the same "typo
-- reads like an absent option" contract log_format and mem_limit already get.
-- The value is read from the argument a shipped LuCI passes and from formvalue
-- when a generation calls without it, the same dual arity the session secret
-- uses, because it differs across the 18.06 .. 23.05 range this package
-- advertises. A refusal is voiced by validate — the message the page shows
-- beside the field — so the write guard below only has to answer the
-- generation that skips parse() and calls write directly.
local function backup_time_refusal(submitted)
	if submitted == nil then
		return nil
	end
	local hh, mm = submitted:match("^(%d%d):(%d%d)$")
	if not hh or tonumber(hh) > 23 or tonumber(mm) > 59 then
		return translate("Backup time is not a time of day in HH:MM between 00:00 and 23:59")
	end
end
o.validate = function(self, value, section)
	local refused = backup_time_refusal(value)
	if refused then
		return nil, refused
	end
	return value
end

o.write = function(self, section, value)
	local submitted = value
	if submitted == nil then
		submitted = self:formvalue(section)
	end
	if submitted == nil then
		-- nothing was submitted at all, so the stored value stands
		return
	end
	if submitted == "" then
		-- An empty submission clears it, the opposite of the session secret
		-- below: the runtime reads an absent backup_time as its own 03:30
		-- default (config_get hhmm main backup_time '03:30'), so the field
		-- has to be able to delete what is stored — an operator who wants
		-- the default back empties the field and saves, instead of the page
		-- keeping a time it no longer shows.
		self:remove(section)
		return
	end
	local refused = backup_time_refusal(submitted)
	if refused then
		return
	end
	Value.write(self, section, submitted)
end

o = s:option(Value, "backup_keep", translate("Backups to keep"),
	translate("How many scheduled copies to keep. The oldest are pruned after each run; a manual save is never pruned."))
o.datatype = "uinteger"
o.placeholder = "7"
-- 9router-go-backup rewrites a count longer than seven digits to 7 and a
-- zero to 1, so neither is a value the page should be able to store.
o.validate = numeric_cap(9999999, 1)

o = s:option(Value, "mem_limit", translate("Memory limit (MiB)"),
	translate("Soft heap ceiling passed to the gateway as GOMEMLIMIT. The garbage collector works harder near it instead of letting the router's OOM killer choose a victim. 0 disables the limit; on a 128 MB device try 64."))
o.datatype = "uinteger"
o.placeholder = "0"
-- 9router-go.init clamps mem_limit at 1048576, the largest Linux accepts;
-- 0 stays valid because it disables the limit.
o.validate = numeric_cap(1048576)

o = s:option(Value, "nofile_limit", translate("Open file limit"),
	translate("File descriptors the gateway may hold. Each proxied stream needs one for the client and one for the upstream. 0 keeps the system default (1024 on most images)."))
o.datatype = "uinteger"
o.placeholder = "4096"
-- The same clamp as mem_limit, for the same reason: Linux rejects an
-- NR_OPEN above 1048576 with EINVAL and the service would not start.
o.validate = numeric_cap(1048576)

-- Trusting proxy headers is what lets a caller claim any client IP, so it is
-- off by default: an operator puts this behind a LAN reverse proxy and then
-- enables it knowing what that means.
o = s:option(Flag, "trust_proxy", translate("Trust proxy headers"),
	translate("Let the gateway honour X-Forwarded-For / X-Real-IP. Off unless the dashboard sits behind a reverse proxy you control — a trusted header is a spoofable one."))
o.default = "0"
-- The gateway's own Cloudflare switch, honoured independently of the flag
-- above: a termination at Cloudflare puts the client IP in a header set
-- trust_proxy does not cover. Same trade, so the same off-by-default flag.
o = s:option(Flag, "trust_cloudflare", translate("Trust Cloudflare headers"),
	translate("Let the gateway trust the connecting-IP header Cloudflare sets. Off unless the dashboard is served through Cloudflare — a trusted header is a spoofable one."))
o.default = "0"
-- The Cloudflare account id, exported as CLOUDFLARE_ACCOUNT_ID: the fallback
-- the gateway reads when a Cloudflare Workers AI connection's own Account ID
-- field is empty, substituted into the {accountId} placeholder of that
-- connection's transport URL. The export is the init script's own rule — 32
-- hex characters, exactly the spelling Cloudflare's API takes — so the page
-- applies the same one: a value the export would drop (the wrong length, a
-- byte outside the hex alphabet) is refused here instead of stored and then
-- ignored with one logd line. An empty field leaves the option unset, which
-- the export reads as "no account id" rather than as a value to refuse.
o = s:option(Value, "cloudflare_account_id", translate("Cloudflare account ID"),
	translate("Account ID the gateway uses for a Cloudflare Workers AI connection that does not name its own. Leave empty unless you connect through Cloudflare Workers AI."))
o.datatype = "string"
o.placeholder = "0af7c3d2e5b6489fa1c4d7e6b2f80913"
o.validate = function(self, value, section)
	if value == nil or value == "" then
		return value
	end
	if #value ~= 32 or value:match("[^0-9A-Fa-f]") then
		return nil, translate("A Cloudflare account ID is 32 hex characters: ") .. value
	end
	return value
end
-- The Secure attribute on the dashboard session cookie, exported as
-- AUTH_COOKIE_SECURE. httpOnly and SameSite=Lax are set either way, so
-- this is the one half of the cookie an operator can ask for: a browser
-- that receives a Secure cookie over plain HTTP never sends it back, so a
-- dashboard reached over plain HTTP would see every login fail. On only
-- when TLS is terminated in front of the package's proxy settings above.
o = s:option(Flag, "auth_cookie_secure", translate("Secure session cookie"),
	translate("Mark the dashboard session cookie Secure. Enable only when the dashboard is reached over HTTPS — a browser that receives a Secure cookie over plain HTTP never sends it back and every login fails."))
o.default = "0"
-- The three web stealth executors' plain-HTTP switches. The gateway reads
-- each with os.Getenv(...) == "1" (gemini_web_stealth.go,
-- deepseek_web_transport.go, grok_web_transport.go), so off (the default)
-- exports nothing and leaves the stealth transport the gateway was built
-- with in place. Turning one on is the switch for a provider whose TLS
-- fingerprint check refuses the stealth transport outright.
o = s:option(Flag, "gemini_web_plain_http", translate("Gemini web: plain HTTP"),
	translate("Send gemini-web requests as plain HTTP instead of through the stealth transport. Off unless gemini-web cannot reach the provider at all."))
o.default = "0"
o = s:option(Flag, "deepseek_web_plain_http", translate("DeepSeek web: plain HTTP"),
	translate("Send deepseek-web requests as plain HTTP instead of through the stealth transport. Off unless deepseek-web cannot reach the provider at all."))
o.default = "0"
o = s:option(Flag, "grok_web_plain_http", translate("Grok web: plain HTTP"),
	translate("Send grok-web requests as plain HTTP instead of through the stealth transport. Off unless grok-web cannot reach the provider at all."))
o.default = "0"
-- The four output-mode flags. The gateway reads RTK_ENABLED as a tripwire
-- (params.go: RTK_ENABLED != "false"), so it ships on and only its own '0'
-- exports the exact RTK_ENABLED=false; the other three are enabled only by the
-- exact "true", so '1' exports CAVEMAN_ENABLED / PONYTAIL_ENABLED /
-- ADHD_ENABLED and '0' (the packaged default) exports nothing — absent is
-- off. Output modes change the shape of the gateway's answers, not which
-- provider is reachable, so every one of them is safe to flip without a
-- reachability side.
o = s:option(Flag, "output_rtk", translate("RTK output mode"),
	translate("The gateway's terse-response mode, on by default. Turning it off exports RTK_ENABLED=false; an empty or non-boolean value reads as the packaged 1."))
o.default = "1"
o = s:option(Flag, "output_caveman", translate("Caveman output mode"),
	translate("Cavestyle answers: short, blunt sentences. Off by default and exports nothing until it reads 1."))
o.default = "0"
o = s:option(Flag, "output_ponytail", translate("Ponytail output mode"),
	translate("Ponytail-style answers: minimal footer per message. Off by default and exports nothing until it reads 1."))
o.default = "0"
o = s:option(Flag, "output_adhd", translate("ADHD output mode"),
	translate("Action-first formatting: the next step leads. Off by default and exports nothing until it reads 1."))
o.default = "0"
-- The opencode executor's two stealth switches. The gateway reads each with
-- os.Getenv(...) == "1" (opencode_stealth.go), so off (the default) exports
-- nothing and leaves the executor's reference transport in place.
o = s:option(Flag, "opencode_plain_http", translate("OpenCode: plain HTTP"),
	translate("Send opencode requests as plain HTTP instead of through the stealth transport. Off unless opencode cannot reach the provider at all."))
o.default = "0"
o = s:option(Flag, "opencode_v2_reference_fingerprint", translate("OpenCode v2: reference fingerprint"),
	translate("Send opencode v2 requests with the reference fingerprint instead of the stealth transport. Off unless the provider refuses the stealth fingerprint outright."))
o.default = "0"
-- Two mirror base URLs for the jailbreak importer's GitHub reads. The
-- gateway reads GITHUB_API_MIRROR / GITHUB_RAW_MIRROR as the base in front
-- of api.github.com and raw.githubusercontent.com (jailbreak_import.go),
-- defaulting to GitHub, so an empty field keeps those hosts in place. A
-- mirror base is a URL, not necessarily an origin: a gh-proxy base carries
-- the upstream path behind its host. The service exports only an http(s)
-- value up to 512 bytes and logs a refusal naming the value, so a field that
-- cannot be used reaches the operator as a log line, not silence.
o = s:option(Value, "github_api_mirror", translate("API mirror (GITHUB_API_MIRROR)"),
	translate("Mirror base URL for api.github.com, for example https://mirror.example.com. Empty keeps GitHub. A path behind the host is allowed."))
o.datatype = "string"
o.placeholder = "https://mirror.example.com"
o = s:option(Value, "github_raw_mirror", translate("Raw mirror (GITHUB_RAW_MIRROR)"),
	translate("Mirror base URL for raw.githubusercontent.com, for example https://mirror.example.com. Empty keeps GitHub. A path behind the host is allowed."))
o.datatype = "string"
o.placeholder = "https://mirror.example.com"
-- The three Azure OpenAI settings. The gateway reads each from the environment
-- (provider_azure.go: AZURE_ENDPOINT, AZURE_API_VERSION, AZURE_DEPLOYMENT) and
-- applies its own fallback when a variable is unset, so empty exports nothing
-- and keeps the gateway's own values — the state a box with no Azure account
-- ships in. The endpoint is validated with the export's own rule and the other
-- two are bounded at 64 characters, Azure's own limit for a deployment name,
-- so what the page stores is what the service exports.
local function parse_azure_endpoint(submitted)
	if submitted == nil or submitted == "" then
		-- an empty field leaves the option unset, which the export reads as
		-- "no endpoint" rather than as a value to refuse
		return submitted
	end
	local rest = submitted:match("^https?://(.*)$")
	if not rest or rest == "" or rest:match("[^0-9A-Za-z.:/]") then
		return nil,
			translate("Azure endpoint must be an http(s) URL: ")
			.. submitted
	end
	return submitted
end

local function azure_bounded(self, value, section)
	if value == nil or value == "" then
		return value
	end
	if #value > 64 then
		return nil,
			translate("Value is longer than 64 characters: ")
			.. value
	end
	return value
end

o = s:option(Value, "azure_endpoint", translate("Azure endpoint (AZURE_ENDPOINT)"),
	translate("Base URL of the Azure OpenAI resource, for example https://my-resource.openai.azure.com. Leave empty to use the gateway's own default."))
o.datatype = "string"
o.placeholder = "https://my-resource.openai.azure.com"
o.validate = function(self, value, section)
	local normalized, refused = parse_azure_endpoint(value)
	if refused then
		return nil, refused
	end
	return normalized or value
end

o = s:option(Value, "azure_api_version", translate("Azure api-version (AZURE_API_VERSION)"),
	translate("Azure OpenAI api-version the gateway calls, for example 2024-10-01-preview. Leave empty for the gateway's own default."))
o.datatype = "string"
o.placeholder = "2024-10-01-preview"
o.validate = azure_bounded

o = s:option(Value, "azure_deployment", translate("Azure deployment (AZURE_DEPLOYMENT)"),
	translate("Name of the Azure OpenAI deployment the gateway calls. Leave empty for the gateway's own default."))
o.datatype = "string"
o.placeholder = "gpt-4"
o.validate = azure_bounded
-- The seven Zcode client-identity overrides. The gateway reads each with
-- zcodeEnvOr — os.Getenv plus a TrimSpace and a fallback (zcode.go) — so an
-- empty field exports nothing and the gateway keeps its own value, which is
-- the state a box with no Zcode identity ships in. The values reach the
-- start-plan request headers (zcodeLLMHeaders), so the page carries the
-- export's own rule — one line of letters, digits, '.', ':', '/', '_' and
-- '-', 128 bytes for the six identity fields and 256 for the seed — and
-- trims the blanks the gateway would trim, so what the page stores is what
-- the service exports and a refused spelling surfaces beside the field.
local function zcode_identity_bounded(limit)
	return function(self, value, section)
		if value == nil or value == "" then
			-- an empty field leaves the option unset, which the export
			-- reads as "no override" rather than as a value to refuse
			return value
		end
		local trimmed = value:gsub("^[ 	]+", ""):gsub("[ 	]+$", "")
		if trimmed:match("[^0-9A-Za-z.:/_-]") or #trimmed > limit then
			return nil,
				translate("One line of at most ") .. limit
				.. translate(" of letters, digits, '.', ':', '/', '_' and '-': ")
				.. value
		end
		return trimmed
	end
end

local zcode_identity_fields = {
	{ "zcode_identity_app_version", "Zcode app version (ZCODE_IDENTITY_APP_VERSION)",
		"App version the start-plan gateway sees. Empty keeps the gateway's own value.",
		"1.2.3" },
	{ "zcode_identity_platform", "Zcode platform (ZCODE_IDENTITY_PLATFORM)",
		"Platform the start-plan gateway sees, for example linux-amd64. Empty keeps the runtime's own GOOS-GOARCH.",
		"linux-amd64" },
	{ "zcode_identity_release_channel", "Zcode release channel (ZCODE_IDENTITY_RELEASE_CHANNEL)",
		"Release channel the start-plan gateway sees, for example stable. Empty keeps production.",
		"stable" },
	{ "zcode_identity_language", "Zcode language (ZCODE_IDENTITY_LANGUAGE)",
		"Client language the start-plan gateway sees, for example zh-CN. Empty keeps en.",
		"zh-CN" },
	{ "zcode_identity_timezone", "Zcode timezone (ZCODE_IDENTITY_TIMEZONE)",
		"Client timezone the start-plan gateway sees, for example Asia/Shanghai. Empty keeps UTC.",
		"Asia/Shanghai" },
	{ "zcode_identity_os_version", "Zcode os version (ZCODE_IDENTITY_OS_VERSION)",
		"Os version the start-plan gateway sees, for example OpenWrt_23.05. Empty keeps unknown.",
		"OpenWrt_23.05" },
}
for _, field in ipairs(zcode_identity_fields) do
	o = s:option(Value, field[1], translate(field[2]), translate(field[3]))
	o.datatype = "string"
	o.placeholder = translate(field[4])
	o.validate = zcode_identity_bounded(128)
end
-- The seed keys the HMAC every session id is derived from (zcodeSessionID),
-- so it is a credential like the secrets above: a password field, with the
-- same empty-submission guard — an untouched Save keeps the stored seed
-- instead of blanking it and handing the box the published default.
o = s:option(Value, "zcode_identity_session_seed",
	translate("Zcode session seed (ZCODE_SESSION_SEED)"),
	translate("Seed the session id is derived from. Replacing it changes every session id the gateway derives — leave this empty to keep the stored seed."))
o.datatype = "string"
o.password = true
o.placeholder = translate("kept from install")
o.validate = zcode_identity_bounded(256)
o.write = function(self, section, value)
	local submitted = value
	if submitted == nil then
		submitted = self:formvalue(section)
	end
	if submitted ~= nil and submitted ~= "" then
		Value.write(self, section, submitted)
	end
end
-- The jailbreak importer's private-network switch. The gateway refuses a
-- jailbreak import whose URL resolves inside the router's own networks —
-- loopback, the LAN, any RFC1918 range — unless JAILBREAK_IMPORT_ALLOW_PRIVATE
-- is the exact "1", so off (the default) exports nothing and the refusal
-- stands. Turning it on lets an operator import from a jailbreak repository
-- hosted on their own network, and hands every authenticated admin the same
-- reach: it is an SSRF surface, and it stays off until asked for.
o = s:option(Flag, "jailbreak_import_allow_private", translate("Jailbreak import: allow private networks"),
	translate("Allow jailbreak imports from URLs that resolve inside the router's own networks (loopback, LAN, RFC1918). Off by default: such imports are refused."))
o.default = "0"
o = s:option(Value, "trusted_proxies", translate("Trusted proxy ranges"),
	translate("Comma-separated CIDR ranges whose forwarded headers are trusted. Read before the flag above."))
o.datatype = "string"
o.placeholder = "192.168.1.0/24"
-- The gateway parses this list with ParseCIDRList and rejects a mistyped
-- entry, so a form typo (192.168.1.0/33, 2001:db8::/129) would export
-- itself and be refused gateway-side — the operator sees "proxy headers
-- ignored" over a value that looks right. What is accepted here is what the
-- gateway itself reads: an IPv4 or IPv6 CIDR, and a bare address (read as
-- /32 or /128), with or without a space after the comma. A wrong entry is
-- refused loudly — validate hands the form the message it shows beside the
-- field — instead of dropping the whole submission silently, which read
-- like an accepted empty save.
local function parse_trusted_proxies(submitted)
	if submitted == nil then
		return nil
	end
	local entries = {}
	for entry in submitted:gmatch("[^,]+") do
		entry = entry:match("^%s*(.-)%s*$")
		if entry ~= "" then
			entries[#entries + 1] = entry
		end
	end
	if #entries == 0 then
		return nil, translate("Trusted proxy list has no address: it is empty or only commas")
	end
	local function refused(entry)
		return nil,
			translate("Trusted proxy entry is not an IPv4 or IPv6 address or CIDR: ") .. entry
	end
	-- Go's netip - the parser the gateway reads this list with - treats a
	-- leading zero as malformed, not as the digit it would spell: "01" is
	-- not the octet one, and "/08" is not the length eight. The page has to
	-- refuse the same spellings, because a stored value the runtime cannot
	-- parse is a page that shows a saved list the gateway never reads.
	local function leading_zero(field)
		return #field > 1 and field:sub(1, 1) == "0"
	end
	for _, entry in ipairs(entries) do
		local bits = entry:match("/(%d%d?%d?)$")
		local addr = (entry:gsub("/%d%d?%d?$", ""))
		local quad = addr:match("^(%d+%.%d+%.%d+%.%d+)$")
		if bits and leading_zero(bits) then
			return refused(entry)
		end
		if quad then
			local octets = {}
			for octet in quad:gmatch("%d+") do
				if leading_zero(octet) then
					return refused(entry)
				end
				octets[#octets + 1] = tonumber(octet)
			end
			if #octets ~= 4 then
				return refused(entry)
			end
			for _, octet in ipairs(octets) do
				if octet > 255 then
					return refused(entry)
				end
			end
			if bits and tonumber(bits) > 32 then
				return refused(entry)
			end
		else
			-- IPv6 shape: hex groups only, at most one "::", 8 groups when
			-- the address is written uncompressed. RFC 4291 allows the low 32
			-- bits to be written as a dotted quad ("2001:db8::192.168.1.1"), and
			-- the gateway parses this list with netip (ParseCIDRList,
			-- internal/auth/session.go), which accepts it. The hex-only charset
			-- below refused it, so a form the runtime reads was an error on the
			-- page. It is expanded to the two 16-bit groups it stands for first, so
			-- one set of group/colon rules judges both spellings; an
			-- out-of-range octet, or a quad that is not the address's final
			-- two groups, leaves text the charset refuses — as netip refuses it.
			local v6 = (addr:gsub("%d+%.%d+%.%d+%.%d+$", function(quad)
				local a, b, c, d = quad:match("^(%d+)%.(%d+)%.(%d+)%.(%d+)$")
				if leading_zero(a) or leading_zero(b)
					or leading_zero(c) or leading_zero(d) then
					return nil
				end
				if tonumber(a) > 255 or tonumber(b) > 255
					or tonumber(c) > 255 or tonumber(d) > 255 then
					return nil
				end
				return ("%x:%x"):format(a * 256 + b, c * 256 + d)
			end))
			local groups, colons = 0, 0
			for _ in v6:gmatch("[^:]+") do
				groups = groups + 1
			end
			for _ in v6:gmatch(":") do
				colons = colons + 1
			end
			local ok = v6:match("^[%x:]+$") == v6 and (groups > 0 or v6 == "::")
			for group in v6:gmatch("[^:]+") do
				if #group > 4 then
					ok = false
				end
			end
			if ok then
				if groups == 0 then
					-- "::" is the unspecified address: the one address with
					-- no non-empty group, which neither the group count above
					-- nor the "::" run tests below can see. netip reads it, and
					-- the IPv4 catch-all this field already accepts (0.0.0.0/0)
					-- is its exact counterpart, so the page must store it.
					ok = v6 == "::"
				else
					local extra = colons - (groups - 1)
					if extra == 0 then
						ok = groups == 8
					elseif extra == 1 then
						-- one "::" between two groups; a lone trailing colon
						-- ("a:b:c:") has no such run and is not an address
						ok = groups <= 7 and v6:find("::", 1, true) ~= nil
					elseif extra == 2 then
						-- "::x" or "x::": the compression run sits at the edge
						ok = groups <= 7 and
							(v6:sub(1, 2) == "::" or v6:sub(-2) == "::")
					else
						ok = false
					end
				end
			end
			if not ok or (bits and tonumber(bits) > 128) then
				return refused(entry)
			end
		end
	end
	return table.concat(entries, ",")
end

o.validate = function(self, value, section)
	local normalized, refused = parse_trusted_proxies(value)
	if refused then
		return nil, refused
	end
	return normalized or value
end

o.write = function(self, section, value)
	local submitted = value
	if submitted == nil then
		submitted = self:formvalue(section)
	end
	if submitted == nil then
		-- nothing was submitted at all, so the stored value stands
		return
	end
	if submitted == "" then
		-- An empty submission clears it, the opposite of the session secret
		-- above: the proxy list is what the gateway exports, so a Save has
		-- to be able to remove it. self:remove() is the platform's own
		-- delete path (uci delete) — storing the empty string instead would
		-- leave an option the config still carries while exporting nothing,
		-- and an operator clearing the field would keep trusting the old
		-- range with no way back from the page.
		self:remove(section)
		return
	end
	local normalized, refused = parse_trusted_proxies(submitted)
	if refused or normalized == nil then
		return
	end
	Value.write(self, section, normalized)
end

o = s:option(ListValue, "log_level", translate("Log level"))
o:value("debug", "debug")
o:value("info", "info")
o:value("warn", "warn")
o:value("error", "error")
o.default = "info"
o.rmempty = false

o = s:option(Value, "log_file", translate("Gateway log file"),
	translate("A file the gateway writes its own log to. Empty keeps the default: the process's stdout, which procd pipes into logd. Prefer /tmp — a path on flash is a wear decision."))
o.datatype = "string"
o.placeholder = translate("none (logd)")

o = s:option(ListValue, "log_format", translate("Log format"))
o:value("text", "text")
o:value("json", "json")
o.default = "text"
o.rmempty = false

-- The JSON body ceiling. The gateway reads MAX_JSON_BODY_SIZE_MB as a
-- first-class key and treats anything outside 1..1024 MiB as a boot
-- failure, so on OpenWrt — where no .env and no environment file exist —
-- this field is the only way to raise the default 10 MiB for an operator
-- whose largest request bodies exceed it. The same bound is enforced here
-- and again at the export, so a typo can never fail the boot.
o = s:option(Value, "max_json_body_mb", translate("JSON body limit (MiB)"),
	translate("Largest JSON request body the gateway buffers. The gateway reads 1-1024 and fails to start on anything else, so a value outside that range exports nothing and is logged. 0 keeps the gateway's own 10 MiB."))
o.datatype = "uinteger"
o.placeholder = "0"
-- 9router-go.init exports MAX_JSON_BODY_SIZE_MB only for a whole number
-- 1..1024, bounding the magnitude before the range test reads it. The page's
-- uinteger datatype stops nowhere, so 2000 and a value too long for the export's
-- own parse both reached UCI and were then dropped with only a logd line; 0
-- stays valid because it is the packaged default, the gateway's own ceiling.
o.validate = numeric_cap(1024)

-- The origin the dashboard is reached at. The gateway reads BASE_URL
-- directly and its ssoBaseURLRequired logic makes the oidc start and saml
-- acs flows refuse the request when it is unset and the request did not
-- arrive over TLS, so an operator whose dashboard origin is plain-LAN has
-- no reachable SSO login until the origin is named. The service applies the
-- same charset here at export time, so a pasted value carrying whitespace or
-- a path is refused and logged rather than handed to the gateway.
-- The export's rule is the init script's own: http:// or https:// followed by
-- a host carrying letters, digits, '.', '-' and ':' and nothing else. That
-- charset is what rules a path out — a '/' is not in it — so pasting
-- 'http://192.168.1.1:20130/dashboard' stored a value the export then dropped
-- with one logd line while the page showed a saved origin. What the page
-- accepts is what the service exports, so the same rule runs here.
local function parse_origin(submitted)
	if submitted == nil or submitted == "" then
		-- an empty field leaves the option unset, which the export reads as
		-- "no origin" rather than as a value to refuse
		return submitted
	end
	local host = submitted:match("^https?://(.*)$")
	if not host then
		return nil,
			translate("External origin must be an http:// or https:// origin: ")
			.. submitted
	end
	if host == "" or host:match("[^0-9A-Za-z.:-]") then
		return nil,
			translate("External origin carries a byte an origin may not: ")
			.. submitted
	end
	return submitted
end

o = s:option(Value, "base_url", translate("External origin (BASE_URL)"),
	translate("Origin the dashboard is reached at, for example http://192.168.1.1:20130. The SSO login flows need it when the dashboard is not served over TLS. An origin only: no path and no trailing slash. Leave empty to leave it unset."))
o.datatype = "string"
o.placeholder = "http://192.168.1.1:20130"
o.validate = function(self, value, section)
	local normalized, refused = parse_origin(value)
	if refused then
		return nil, refused
	end
	return normalized or value
end

-- The loopback URLs the gateway exports into CLI-tool configs. The gateway
-- reads ANTHROPIC_BASE_URL and NINEROUTER_URL as plain strings, checking only
-- that they are non-empty (clitools.go), and the connect flow writes the value
-- into the tool's own settings file, so a value that is not an http(s) URL is a
-- broken client config the operator cannot see from the router. The service
-- applies the same rule at export time (cli_url_ok in 9router-go.init: http(s)
-- scheme, host-port-path charset, 256-byte bound), so what the page accepts is
-- what the service exports.
local function parse_cli_url(submitted)
	if submitted == nil or submitted == "" then
		-- an empty field leaves the option unset, which the export reads as
		-- "no URL" rather than as a value to refuse
		return submitted
	end
	local rest = submitted:match("^https?://(.*)$")
	if not rest then
		return nil,
			translate("Loopback URL must be an http:// or https:// URL: ")
			.. submitted
	end
	if #submitted > 256 then
		return nil,
			translate("Loopback URL is longer than 256 bytes: ")
			.. submitted
	end
	if rest == "" or rest:match("[^0-9A-Za-z.:/_-]") then
		return nil,
			translate("Loopback URL carries a byte a URL may not: ")
			.. submitted
	end
	return submitted
end

o = s:option(Value, "anthropic_base_url",
	translate("Claude Code base URL (ANTHROPIC_BASE_URL)"),
	translate("Loopback URL the gateway exports into CLI-tool configs, for example http://127.0.0.1:20130. The gateway's CLI-tools page reads it to report whether a tool is configured, and the connect flow writes it into the tool's own settings file. Empty (the default) leaves it unset and the tools read as unconfigured."))
o.datatype = "string"
o.placeholder = "http://127.0.0.1:20130"
o.validate = function(self, value, section)
	local normalized, refused = parse_cli_url(value)
	if refused then
		return nil, refused
	end
	return normalized or value
end

o = s:option(Value, "ninerouter_url",
	translate("9router loopback URL (NINEROUTER_URL)"),
	translate("Loopback URL the gateway exports into CLI-tool configs, for example http://127.0.0.1:20130. Usually the same as the Claude Code base URL. Empty (the default) leaves it unset."))
o.datatype = "string"
o.placeholder = "http://127.0.0.1:20130"
o.validate = function(self, value, section)
	local normalized, refused = parse_cli_url(value)
	if refused then
		return nil, refused
	end
	return normalized or value
end
-- Where the database file lives. The gateway resolves the database through
-- DATABASE_URL and then DB_PATH, with DATA_DIR/db/data.sqlite as the default,
-- and creates the directory holding the file itself. Empty keeps the packaged
-- layout; a path on a USB mount keeps the database off flash. postinst names
-- the directory holding it to sysupgrade, so a "keep settings" flash does not
-- discard it.
o = s:option(Value, "db_path", translate("Database file (DB_PATH)"),
	translate("Absolute path of the SQLite database, for a USB mount. Leave empty for the default in the data directory. The directory holding it must be writable storage that sysupgrade keeps; postinst adds it to /etc/sysupgrade.conf."))
o.datatype = "string"
o.placeholder = "/mnt/sda1/9router/data.sqlite"
o.rmempty = false

-- Every consumer resolves this path verbatim: the init script exports the
-- stored value as DB_PATH without touching it, the gateway resolves it
-- against its procd cwd (/) and postinst's keep_dirs only follows a /*/*
-- spelling, so a relative value is stored, exported, resolved against /
-- and left out of the keep set — the page shows a saved path nothing
-- uses. The data_dir field above refuses the same spelling with the same
-- rule, and the empty submission still clears the option, which every
-- reader maps to the packaged layout.
local function parse_db_path(value)
	if value == "" then
		-- The default spelling, not a path: nothing is exported.
		return ""
	end
	if not value:match("^/") or value:match("%s") then
		return nil, translate("Database file must be an absolute path: ") .. value
	end
	return value
end

o.validate = function(self, value, section)
	local normalized, refused = parse_db_path(value)
	if refused then
		return nil, refused
	end
	return normalized or value
end

o.write = function(self, section, value)
	local submitted = value
	if submitted == nil then
		submitted = self:formvalue(section)
	end
	if submitted == nil then
		-- nothing was submitted at all, so the stored value stands
		return
	end
	if submitted == "" then
		-- An empty submission clears it: the init script reads an absent
		-- option as "export nothing", so the field has to be able to
		-- reach that state instead of storing a path the operator did
		-- not ask for.
		self:remove(section)
		return
	end
	local normalized, refused = parse_db_path(submitted)
	if refused or normalized == nil then
		return
	end
	Value.write(self, section, normalized)
end

-- The session secret. postinst fills it once from /dev/urandom at install
-- time and the gateway uses it to sign dashboard sessions; rotating it
-- invalidates every open session, which is the point of offering it here —
-- an operator who believes a secret leaked has had to reach for a shell and
-- a uci command to replace one that the page otherwise shows as configured.
-- It is a password field for the same reason initial_password is: the value
-- is the credential, and /etc/config is world-readable.
o = s:option(Value, "jwt_secret", translate("Session secret"))
o.datatype = "string"
o.password = true
o.placeholder = translate("kept from install")
o.description = translate("Signs dashboard sessions. Replacing it signs every open session out — change it from the dashboard and leave this empty to keep the stored secret.")
-- A password field submits empty unless it is typed into, and the base write
-- stores what was submitted: every Save on this page would then blank the
-- secret postinst generated from /dev/urandom, signing out every dashboard
-- session on every restart (openwrt/9router-go.config: empty means the
-- gateway mints a new one each start). Replacing the secret stays possible —
-- typing a value overwrites — so the guard is only the empty submission. The
-- value is read from the argument a shipped LuCI passes and from formvalue
-- when a generation calls without it, because the arity differs across the
-- 18.06 .. 23.05 range this package advertises.
o.write = function(self, section, value)
	local submitted = value
	if submitted == nil then
		submitted = self:formvalue(section)
	end
	if submitted ~= nil and submitted ~= "" then
		Value.write(self, section, submitted)
	end
end

-- The two other secrets the gateway reads from the environment, both with a
-- hardcoded fallback. postinst fills each one once from /dev/urandom, so the
-- page is how an operator rotates one that might have leaked — and the same
-- empty-submission guard applies: an untouched Save must keep the value
-- postinst generated, not blank it and hand the box back the published
-- default.
local function secret_field(option, title, description)
	local o = s:option(Value, option, translate(title))
	o.datatype = "string"
	o.password = true
	o.placeholder = translate("kept from install")
	o.description = translate(description)
	o.write = function(self, section, value)
		local submitted = value
		if submitted == nil then
			submitted = self:formvalue(section)
		end
		if submitted ~= nil and submitted ~= "" then
			Value.write(self, section, submitted)
		end
	end
end
secret_field("api_key_secret", "API key secret",
	"Signs the gateway's API keys. Replacing it invalidates every key already issued — leave this empty to keep the stored secret.")
secret_field("machine_id_salt", "Machine id salt",
	"Salts the machine id the gateway reports. Replacing it changes the id every consumer sees — leave this empty to keep the stored salt.")
-- The Antigravity OAuth app override pair. The gateway reads each with
-- os.Getenv (handlers/oauth/antigravity.go) and keeps the app it ships
-- with while the variable is empty or absent, so empty (the default)
-- exports nothing. Set both to point antigravity at an OAuth app you
-- control; the init refuses anything past 256 bytes.
o = s:option(Value, "antigravity_oauth_client_id", translate("Antigravity OAuth client id"),
	translate("OAuth client id for antigravity. Empty keeps the app the gateway ships with."))
o.datatype = "string"
o.placeholder = translate("kept from install")
o = s:option(Value, "antigravity_oauth_client_secret", translate("Antigravity OAuth client secret"),
	translate("OAuth client secret for antigravity. Empty keeps the app the gateway ships with."))
o.datatype = "string"
o.password = true
o.placeholder = translate("kept from install")
-- The two GitHub Copilot profile overrides. The gateway reads each from its
-- environment (github_copilot_profile.go): GITHUB_COPILOT_CLI_VERSION is the
-- "copilot/<version>" user agent it sends toward the Copilot endpoints and
-- GITHUB_COPILOT_MACHINE_ID the x-client-machine-id header the real CLI
-- sends as one stable device id. The gateway bounds only the version on its
-- side and reads the machine id verbatim, so the service's guard is what
-- keeps an unshaped value out of an outbound request header, and a refused
-- value reaches the operator as a log line rather than silence. Both are
-- opt-in: an empty field keeps the gateway's packaged version and its own
-- per-process device id, the state a fresh box ships in.
o = s:option(Value, "github_copilot_cli_version", translate("Copilot CLI version (GITHUB_COPILOT_CLI_VERSION)"),
	translate("Optional Copilot CLI version the gateway reports, for example 1.0.104. Empty keeps the version the gateway ships with."))
o.datatype = "string"
o.placeholder = translate("1.0.104")
o = s:option(Value, "github_copilot_machine_id", translate("Copilot machine id (GITHUB_COPILOT_MACHINE_ID)"),
	translate("Stable device id sent as the x-client-machine-id header. Enter a UUID, for example 0123abcd-4567-89ab-cdef-0123456789ab. Empty mints a per-start id."))
o.datatype = "string"
o.placeholder = translate("0123abcd-4567-89ab-cdef-0123456789ab")
-- A password field submits empty unless it is typed into, and the base
-- write stores the submission: an untouched Save would blank the stored
-- secret and hand the next start the gateway's own app over a deliberate
-- one. Replacing the secret stays possible — typing a value overwrites —
-- so the guard is only the empty submission, the same one the generated
-- secrets above carry.
o.write = function(self, section, value)
	local submitted = value
	if submitted == nil then
		submitted = self:formvalue(section)
	end
	if submitted ~= nil and submitted ~= "" then
		Value.write(self, section, submitted)
	end
end

secret_field("reserved_api_key", "Reserved API key",
	"The operator's own client key, exported as 9ROUTER_API_KEY. The gateway refuses to import a second copy of this key — leave this empty to keep the stored one.")
-- The update channel's three settings, exported as UPDATE_REPO / UPDATE_URL /
-- UPSTREAM_API_BASE. The gateway reads each from the environment (updater.go:
-- UPDATE_URL with the packaged version manifest as its fallback, UPDATE_REPO
-- with luqman-v1/9router-go, UPSTREAM_API_BASE with api.github.com), so an
-- empty field exports nothing and keeps the gateway's own channel. On a router
-- there is no .env and no environment file, so these three are the only way
-- to point the updater at a fork's manifest, a fork's repo, or a mirror in
-- front of api.github.com. Each field carries the export's own rule as its
-- validate, so what the page stores is what the service exports.
local function update_url_field(option, title, description)
	local o = s:option(Value, option, translate(title), translate(description))
	o.datatype = "string"
	o.validate = function(self, value, section)
		if value == nil or value == "" then
			-- an empty field leaves the option unset, which the export reads
			-- as "no override" rather than as a value to refuse
			return value
		end
		if not value:match("^https?://") or #value > 512 then
			return nil,
				translate("Must be an http(s) URL up to 512 characters: ")
				.. value
		end
		return value
	end
	return o
end

update_url_field("update_url", "Version manifest URL (UPDATE_URL)",
	"URL of the version manifest the gateway checks, for example https://raw.example.com/9router-go/main/version.json. Empty keeps the packaged manifest.")
update_url_field("upstream_api_base", "GitHub API base (UPSTREAM_API_BASE)",
	"Base URL in front of api.github.com, for example https://ghproxy.net. A path behind the host is allowed. Empty keeps api.github.com.")
o = s:option(Value, "update_repo", translate("Update repository (UPDATE_REPO)"),
	translate("The 'owner/repo' slug whose GitHub releases the gateway checks, for example luqman-v1/9router-go. Empty keeps the packaged repository."))
o.datatype = "string"
o.placeholder = "luqman-v1/9router-go"
o.validate = function(self, value, section)
	if value == nil or value == "" then
		return value
	end
	if #value > 128 or value:match("[^0-9A-Za-z._/-]") then
		return nil,
			translate("Must be an 'owner/repo' slug of at most 128 characters: ")
			.. value
	end
	return value
end

-- The two Kiro executor settings, both empty (the default) exporting
-- nothing. The executor reads NINEROUTER_KIRO_CREATE_RESPONSE then
-- KIRO_CREATE_RESPONSE and maps every spelling outside {always, off}
-- back to its own default, auto (kiro_createresponse.go), so the list
-- carries exactly the executor's mode words: a value the service would
-- refuse is not offered here. The integrity gate reads KIRO_INTEGRITY_GATE
-- and stays on unless the value names one of the executor's own off words
-- (kiro_normalize.go), so this list is a disable switch and leaving it
-- unset keeps the gate on.
o = s:option(ListValue, "kiro_create_response", translate("Kiro CreateResponse mode (KIRO_CREATE_RESPONSE)"),
	translate("How the Kiro executor speaks the CreateResponse API. Leave empty for the executor's own default, auto."))
o:value("auto", translate("auto — the executor decides"))
o:value("always", translate("always — every turn uses CreateResponse"))
o:value("off", translate("off — never use CreateResponse"))
o.rmempty = true
o = s:option(ListValue, "kiro_integrity_gate", translate("Kiro integrity gate (KIRO_INTEGRITY_GATE)"),
	translate("Disable the full-turn integrity pass: Kiro fragments one tool call across frames, so the arguments are only complete at end of stream. Leave empty to keep the gate on."))
o:value("off", translate("off — emit what has arrived"))
o:value("0", translate("0 — emit what has arrived"))
o:value("false", translate("false — emit what has arrived"))
o:value("no", translate("no — emit what has arrived"))
o:value("disabled", translate("disabled — emit what has arrived"))
o.rmempty = true

-- The three agy settings. The ACP executor reads AGY_PATH and
-- AGY_ACP_DATA_DIR from the environment (acp/agy/turn.go, agy_acp.go) and
-- falls back to the image's own binary and state directory while either
-- is empty or absent, so an empty field keeps those defaults. The service
-- exports each only as an absolute path: every consumer resolves the value
-- against the gateway's procd cwd (/), so the page stores only what the
-- service exports. The pool kill switch is the opposite shape — the
-- gateway disables the pool on "0" or "false" (acp/agy/pool.go) and runs
-- it otherwise — so the flag ships on and turning it off is what exports
-- AGY_ACP_POOL=false.
local function parse_agy_path(value)
	if value == nil or value == "" then
		return value
	end
	if not value:match("^/") or value:match("%s") then
		return nil,
			translate("Must be an absolute path: ") .. value
	end
	return value
end

o = s:option(Value, "agy_path", translate("Antigravity Code binary (AGY_PATH)"),
	translate("Absolute path of the agy binary the executor runs. Leave empty for the image's own."))
o.datatype = "string"
o.placeholder = "/opt/agy/agy"
o.validate = function(self, value, section)
	local normalized, refused = parse_agy_path(value)
	if refused then
		return nil, refused
	end
	return normalized or value
end

o = s:option(Value, "agy_acp_data_dir", translate("ACP data directory (AGY_ACP_DATA_DIR)"),
	translate("Absolute directory holding the ACP pool's state. Leave empty for the image's own."))
o.datatype = "string"
o.placeholder = "/opt/9router/agy-acp"
o.validate = function(self, value, section)
	local normalized, refused = parse_agy_path(value)
	if refused then
		return nil, refused
	end
	return normalized or value
end

o = s:option(Flag, "agy_acp_pool", translate("ACP pool"),
	translate("Run the Antigravity Code ACP pool. Off disables it and exports AGY_ACP_POOL=false; on keeps the gateway's own default."))
o.default = "1"
-- The retired master key, exported as ROUTER_MASTER_KEY_PREVIOUS. The
-- gateway's vault accepts a DEK wrapped under either key, so the old key
-- held here for the revert window is what makes a rotation two-way: move
-- the new key back into ROUTER_MASTER_KEY and this one stays accepted, and
-- the rotation is reverted. The field is read-only on purpose — the
-- sequence is a CLI one (uci set the old key, then clear the option once
-- the window closes), and an edit on the page mid-window would silently
-- drop the key a revert needs. A password field, so the stored key stays
-- masked and an untouched Save submits nothing that could blank it.
o = s:option(Value, "router_master_key_previous", translate("Previous master key (ROUTER_MASTER_KEY_PREVIOUS)"),
	translate("Retired master key the vault accepts during a rotation's revert window. Set and clear it on the CLI; the page never stores it."))
o.datatype = "string"
o.password = true
o.readonly = true
o.placeholder = translate("kept from install")
o.write = function(self, section, value)
	local submitted = value
	if submitted == nil then
		submitted = self:formvalue(section)
	end
	if submitted ~= nil and submitted ~= "" then
		Value.write(self, section, submitted)
	end
end
-- The MITM root CA installer's kill switch. The gateway generates its MITM
-- root CA and saves it either way and skips only the system trust store step
-- (cert.go installRootCA), which on Linux copies the certificate into
-- /usr/local/share/ca-certificates and runs update-ca-certificates under
-- sudo — neither exists on a router, so the install fails on every boot and
-- prints a warning for a step that cannot succeed. Only the exact "1"
-- exports NO_INSTALL_CA, so off (the default) changes nothing; setting it
-- does not stop the gateway generating the CA, only where the box trusts it.
o = s:option(Flag, "no_install_ca", translate("MITM CA: skip system install"),
	translate("Do not install the gateway's MITM root CA into the system trust store. The gateway still generates and saves it; the install step (sudo cp into /usr/local/share/ca-certificates plus update-ca-certificates) fails on every OpenWrt boot anyway."))
o.default = "0"
-- The vault's key-encryption key. postinst fills it once from
-- /dev/urandom and the gateway never mints one itself: empty leaves the
-- vault disabled and provider credentials in plaintext, and replacing a
-- key that already sealed rows leaves those rows unopenable for good.
-- secret_field's guard is what makes the page read-only for it — an
-- untouched Save submits empty and keeps the stored key.
secret_field("router_master_key", "Router master key",
	"Encrypts the provider credentials the gateway stores. Replacing a key that already sealed rows makes those rows unopenable — leave this empty to keep the stored key.")
-- The force-fallback switch. The gateway answers the fallback message
-- when every provider it knows is unavailable — and only when
-- FORCE_FALLBACK_ON_ALL_UNAVAILABLE reads "true"
-- (handlers/chat/force_fallback.go: EqualFold). The service exports both
-- states of the flag, the same two-way shape auto_update carries, so what
-- the page stores is what the service exports: off (the default) exports
-- "false", on exports "true".
o = s:option(Flag, "force_fallback", translate("Fallback when every provider is down"),
	translate("Answer with the fallback message instead of a provider error when every provider is unavailable."))
o.default = "0"

secret_field("github_token", "GitHub token",
	"Sent as Authorization: Bearer $GITHUB_TOKEN to api.github.com by the jailbreak importer and the skills search, which read GITHUB_TOKEN to leave the anonymous 60-requests-per-hour quota. Empty (the default) exports nothing and every call stays anonymous; the init exports a value only as one word of the token alphabet up to 256 bytes. Leave this empty to keep the stored token.")

-- The prompt-injection guard, the one flag that ships on. The gateway reads
-- it inverted (internal/app/params.go: NoInjectionGuard =
-- INJECTION_GUARD_DISABLED == "true"), so a checked box (the default) is the
-- armed state and exports nothing, while unchecking it exports the variable
-- that disables the guard: documents the dashboard retrieves, tool results
-- and chat histories are then no longer screened for instructions that steer
-- the model. The default is armed because the guard is the safe state, and
-- unchecking it is a fail-open an operator asks for on purpose.
o = s:option(Flag, "injection_guard", translate("Prompt injection guard"),
	translate("Screen documents the dashboard retrieves, tool results and chat histories for instructions that steer the model. Checked (the default) is armed; unchecking it exports INJECTION_GUARD_DISABLED and is a deliberate fail-open."))
o.default = "1"
-- A password field submits empty unless it is typed into, and the base
-- write stores the submission: an untouched Save would blank the stored
-- secret and hand the next start the packaged app over a deliberate one.
-- Replacing the secret stays possible — typing a value overwrites — so the
-- guard is only the empty submission, the same one the generated secrets
-- above carry.
local function secret_o(option, label, description)
	local o = s:option(Value, option, translate(label), translate(description))
	o.datatype = "string"
	o.password = true
	o.placeholder = translate("kept from install")
	o.write = function(self, section, value)
		local submitted = value
		if submitted == nil then
			submitted = self:formvalue(section)
		end
		if submitted ~= nil and submitted ~= "" then
			Value.write(self, section, submitted)
		end
	end
	return o
end
-- The CodeBuddy (CN and INTL) and Cline OAuth app override pairs. The
-- gateway reads each with envOr (providers/oauth.go) and keeps the app it
-- ships with while the value is empty or absent, so empty (the default)
-- exports nothing. Set a pair to point that provider's token exchange at an
-- OAuth app you control; the init refuses anything past 256 bytes. Each
-- client id names the app; each secret is the credential.
o = s:option(Value, "codebuddy_cn_oauth_client_id", translate("CodeBuddy CN OAuth client id"),
	translate("OAuth client id for codebuddy-cn. Empty keeps the app the gateway ships with."))
o.datatype = "string"
o.placeholder = translate("kept from install")
secret_o("codebuddy_cn_oauth_client_secret", "CodeBuddy CN OAuth client secret",
	"OAuth client secret for codebuddy-cn. Empty keeps the app the gateway ships with.")
o = s:option(Value, "codebuddy_intl_oauth_client_id", translate("CodeBuddy INTL OAuth client id"),
	translate("OAuth client id for codebuddy-intl. Empty keeps the app the gateway ships with."))
o.datatype = "string"
o.placeholder = translate("kept from install")
secret_o("codebuddy_intl_oauth_client_secret", "CodeBuddy INTL OAuth client secret",
	"OAuth client secret for codebuddy-intl. Empty keeps the app the gateway ships with.")
o = s:option(Value, "cline_oauth_client_id", translate("Cline OAuth client id"),
	translate("OAuth client id for cline. Empty keeps the app the gateway ships with."))
o.datatype = "string"
o.placeholder = translate("kept from install")
secret_o("cline_oauth_client_secret", "Cline OAuth client secret",
	"OAuth client secret for cline. Empty keeps the app the gateway ships with.")
-- The two desktop-app paths the gateway reads from the environment, exported
-- only when set. mcodelease's ResolveDataDir reads MINIMAX_DESKTOP_DATA_DIR to
-- find the desktop install a lease connection borrows from
-- (proxy/executor/mcodelease/mcodelease.go) and resolves it with an absolute
-- path or errors out, and the dashboard's AutoClaw credits handler reads
-- AUTOCLAW_SNAPSHOT to find the credits snapshot it serves
-- (handlers/dashboard/autoclaw_credits.go) and opens the file it names. Each
-- keeps its own default while the variable is unset, so empty — the default —
-- stores and exports nothing. The service refuses a relative value and one
-- past 256 bytes, so the page carries the same rule: what the page stores is
-- what the service exports.
local function parse_desktop_path(value)
	if value == "" then
		-- The default spelling, not a path: nothing is exported.
		return ""
	end
	if not value:match("^/") then
		return nil, translate("Must be an absolute path: ") .. value
	end
	if #value > 256 then
		return nil, translate("Must be 256 bytes or fewer: ") .. #value
	end
	return value
end

o = s:option(Value, "minimax_desktop_data_dir", translate("Desktop data dir (MINIMAX_DESKTOP_DATA_DIR)"),
	translate("Absolute path of the desktop app's data directory, for a lease connection that borrows its sign-in. Leave empty for the gateway's own default."))
o.datatype = "string"
o.placeholder = "/mnt/sda1/9router/desktop"
o.validate = function(self, value, section)
	local normalized, refused = parse_desktop_path(value)
	if refused then
		return nil, refused
	end
	return normalized or value
end

o = s:option(Value, "autoclaw_snapshot", translate("AutoClaw credits snapshot (AUTOCLAW_SNAPSHOT)"),
	translate("Absolute path of the AutoClaw credits snapshot the dashboard serves. Leave empty for the collector's own location."))
o.datatype = "string"
o.placeholder = "/mnt/sda1/9router/state/autoclaw-credits.json"
o.validate = function(self, value, section)
	local normalized, refused = parse_desktop_path(value)
	if refused then
		return nil, refused
	end
	return normalized or value
end


-- The seven OAuth app override pairs (providers/oauth.go in the gateway:
-- codex, github, gemini-cli, xai, qoder, qoder-cn, qoder-team). The gateway
-- reads each variable with os.Getenv and keeps the app it ships with while
-- with while it is empty or absent, so empty (the default) exports nothing and
-- the packaged app stays in use. qoder, qoder-cn and qoder-team ship no app of
-- their own at all, so those three pairs carry nothing but what an option
-- names here. Set a pair to point one provider at an OAuth app you
-- control; the service applies the same 256-byte bound at export time, so
-- what the page stores is what the service exports.
local function oauth_bounded(self, value, section)
	if value ~= nil and value ~= "" and #value > 256 then
		return nil,
			translate("OAuth credentials are not longer than 256 bytes: ")
			.. value
	end
	return value
end

o = s:option(Value, "codex_oauth_client_id", translate("Codex OAuth client id"),
	translate("OAuth client id for codex (OpenAI). Empty keeps the app the gateway ships with."))
o.datatype = "string"
o.validate = oauth_bounded
o = s:option(Value, "github_oauth_client_id", translate("GitHub OAuth client id"),
	translate("OAuth client id for github. Empty keeps the app the gateway ships with."))
o.datatype = "string"
o.validate = oauth_bounded
o = s:option(Value, "gemini_cli_oauth_client_id",
	translate("Gemini CLI OAuth client id"),
	translate("OAuth client id for gemini-cli. Empty keeps the app the gateway ships with."))
o.datatype = "string"
o.validate = oauth_bounded
o = s:option(Value, "xai_oauth_client_id", translate("xAI OAuth client id"),
	translate("OAuth client id for xai. Empty keeps the app the gateway ships with."))
o.datatype = "string"
o.validate = oauth_bounded
o = s:option(Value, "qoder_oauth_client_id", translate("Qoder OAuth client id"),
	translate("OAuth client id for qoder. The gateway ships no app of its own, so only an option here names one."))
o.datatype = "string"
o.validate = oauth_bounded
o = s:option(Value, "qoder_cn_oauth_client_id",
	translate("Qoder CN OAuth client id"),
	translate("OAuth client id for qoder-cn. The gateway ships no app of its own, so only an option here names one."))
o.datatype = "string"
o.validate = oauth_bounded
o = s:option(Value, "qoder_team_oauth_client_id",
	translate("Qoder Team OAuth client id"),
	translate("OAuth client id for qoder-team. The gateway ships no app of its own, so only an option here names one."))
o.datatype = "string"
o.validate = oauth_bounded
secret_field("codex_oauth_client_secret", "Codex OAuth client secret",
	"OAuth client secret for codex (OpenAI). Empty keeps the app the gateway ships with — leave this empty to keep the stored secret.")
secret_field("github_oauth_client_secret", "GitHub OAuth client secret",
	"OAuth client secret for github. Empty keeps the app the gateway ships with — leave this empty to keep the stored secret.")
secret_field("gemini_cli_oauth_client_secret", "Gemini CLI OAuth client secret",
	"OAuth client secret for gemini-cli. Empty keeps the app the gateway ships with — leave this empty to keep the stored secret.")
secret_field("xai_oauth_client_secret", "xAI OAuth client secret",
	"OAuth client secret for xai. Empty keeps the app the gateway ships with — leave this empty to keep the stored secret.")
secret_field("qoder_oauth_client_secret", "Qoder OAuth client secret",
	"OAuth client secret for qoder. The gateway ships no app of its own — leave this empty to keep the stored one.")
secret_field("qoder_cn_oauth_client_secret", "Qoder CN OAuth client secret",
	"OAuth client secret for qoder-cn. The gateway ships no app of its own — leave this empty to keep the stored one.")
secret_field("qoder_team_oauth_client_secret", "Qoder Team OAuth client secret",
	"OAuth client secret for qoder-team. The gateway ships no app of its own — leave this empty to keep the stored one.")

-- The two ZCode plan settings. The device-code OAuth flow reads
-- ZCODE_OAUTH_ORIGIN as the base of the z.ai endpoints it calls
-- (handlers/oauth/zcode_device.go: zcodeOAuthOrigin, defaulting to
-- https://zcode.z.ai while the variable is empty or absent), and the
-- executor reads ZCODE_PLAN_JWT as the bearer token it sends when no
-- dashboard connection carries one (executor/zcode.go: zcodeResolveJWT).
-- Both default to empty and export nothing, and the service applies the
-- same rules here at export time, so what the page accepts is what the
-- service exports.
local function parse_zcode_origin(submitted)
	if submitted == nil or submitted == "" then
		-- an empty field leaves the option unset, which the export reads as
		-- "no origin" rather than as a value to refuse
		return submitted
	end
	local host = submitted:match("^https?://(.*)$")
	if not host then
		return nil,
			translate("ZCode origin must be an http:// or https:// origin: ")
			.. submitted
	end
	if host == "" or host:match("[^0-9A-Za-z.:-]") then
		return nil,
			translate("ZCode origin carries a byte an origin may not: ")
			.. submitted
	end
	return submitted
end

o = s:option(Value, "zcode_oauth_origin", translate("ZCode OAuth origin (ZCODE_OAUTH_ORIGIN)"),
	translate("Origin of the z.ai endpoints the ZCode device-code login calls, for example https://zcode.z.ai. An origin only: no path and no trailing slash. Empty keeps the gateway's own default."))
o.datatype = "string"
o.placeholder = "https://zcode.z.ai"
o.validate = function(self, value, section)
	local normalized, refused = parse_zcode_origin(value)
	if refused then
		return nil, refused
	end
	return normalized or value
end
-- The extra CA bundle, exported as NODE_EXTRA_CA_CERTS. The gateway reads
-- the variable as a plain present/absent switch (proxy/gzip_request.go,
-- freebuff_identity.go): non-empty means a bundle is on disk, and the value
-- is that bundle's own path, so an empty field exports nothing and the
-- system roots stand. The gateway opens the bundle once at startup, so the
-- page stores only an absolute path under the configured data_dir or /etc —
-- the export refuses the same spellings, so what the page stores is what
-- the service exports.
local function parse_extra_ca_certs(value)
	if value == nil or value == "" then
		return value
	end
	if not value:match("^/") or value:match("%s") then
		return nil,
			translate("Must be an absolute path: ") .. value
	end
	if #value > 256 then
		return nil,
			translate("Must be at most 256 bytes") .. ": " .. value
	end
	return value
end

o = s:option(Value, "extra_ca_certs", translate("Extra CA bundle (NODE_EXTRA_CA_CERTS)"),
	translate("Absolute path of an extra CA bundle the gateway loads beside the system roots, under the configured data_dir or /etc. Leave empty for the system roots alone."))
o.datatype = "string"
o.placeholder = "/etc/9router-go/extra-ca.pem"
o.validate = function(self, value, section)
	local normalized, refused = parse_extra_ca_certs(value)
	if refused then
		return nil, refused
	end
	return normalized or value
end

secret_field("zcode_plan_jwt", "ZCode plan JWT",
	"Bearer token the gateway sends to the ZCode plan endpoint when no dashboard connection carries one, exported as ZCODE_PLAN_JWT. Leave this empty to keep the stored token.")
o = s:option(Value, "minimax_headers_timeout_ms", translate("MiniMax Code response header timeout (ms)"),
	translate("How long the MiniMax Code regions wait for response headers, in milliseconds. They can hold the headers until generation finishes; raise the wait for them alone. 0 keeps the gateway's own bound."))
o.datatype = "uinteger"
o.placeholder = "0"
-- The gateway clamps anything above its 30-minute ceiling instead of
-- honouring it, so the page must not store a value that changes under
-- the operator; the floor is 1 because the export drops zero entirely.
o.validate = numeric_cap(1800000, 1)

-- The pprof switch. The gateway registers /debug/pprof only when
-- PPROF_ENABLED reads "true" (handlers/router.go: EqualFold), and the
-- endpoint hands goroutine, heap and CPU profiles to anyone who can
-- reach the gateway, so the default is off and the description warns
-- to keep the bind address on localhost while profiling.
o = s:option(Flag, "pprof", translate("Expose /debug/pprof profiling"),
	translate("Register the Go runtime profiling endpoint at /debug/pprof, for diagnosing a wedged gateway. Anyone who can reach the gateway can read its profiles, so keep the bind address on localhost (the default) while this is on. Off — the default — registers nothing."))
o.default = "0"

o = s:option(Value, "qoder_model_queue_max_wait_ms", translate("Qoder model queue wait (ms)"),
	translate("How long a Qoder request waits in the model queue for a free slot, in milliseconds. 0 keeps the gateway's own bound."))
o.datatype = "uinteger"
o.placeholder = "0"
-- The init refuses a value past seven digits as a paste error, so the
-- page must not store one the export then drops; the floor is 1 because
-- the export drops zero entirely.
o.validate = numeric_cap(9999999, 1)

o = s:option(Value, "seat_attempt_budget_ms", translate("Seat attempt budget (ms)"),
	translate("How long one seat attempt may keep retrying before the gateway gives it up, in milliseconds. 0 keeps the gateway's own budget."))
o.datatype = "uinteger"
o.placeholder = "0"
-- The init exports only positive values up to 600000 and refuses anything
-- larger with a log line, so the page must not store a value the export
-- then drops; the floor is 1 because the export drops zero entirely.
o.validate = numeric_cap(600000, 1)

-- The upstream proxy and its bypass list. The gateway's net/http transport
-- dials providers through ProxyFromEnvironment, and syncEnvFromViper mirrors
-- ALL_PROXY into the two http(s) variables (config.go), so on OpenWrt — no
-- .env, no environment file — these two fields are the only way to reach a
-- provider through a parent proxy, a tunnel or an HTTPS-inspecting image.
-- Empty keeps the gateway dialing providers directly.
-- What the page stores is what the service exports: the export applies the
-- same rules here, so a spelling it would refuse is refused beside the field
-- rather than stored and then dropped with only a logd line.
local function parse_upstream_proxy(submitted)
	if submitted == nil or submitted == "" then
		-- an empty field leaves the option unset, which the export reads as
		-- "no proxy" rather than as a value to refuse
		return submitted
	end
	if not submitted:match("^https?://.") and not submitted:match("^socks5://.") then
		return nil,
			translate("Upstream proxy must be an http, https or socks5 URL: ")
			.. submitted
	end
	if #submitted > 512 then
		return nil,
			translate("Value is longer than 512 bytes: ")
			.. submitted
	end
	return submitted
end

local function no_proxy_bounded(self, value, section)
	if value == nil or value == "" then
		return value
	end
	if #value > 512 then
		return nil,
			translate("Value is longer than 512 bytes: ")
			.. value
	end
	return value
end

o = s:option(Value, "upstream_proxy", translate("Upstream proxy"), translate(
	"URL of the proxy every upstream call is dialed through, exported as HTTP_PROXY, HTTPS_PROXY and ALL_PROXY. Leave empty to let the gateway reach providers directly."))
o.datatype = "string"
o.placeholder = "http://lan:3128"
o.validate = function(self, value, section)
	local normalized, refused = parse_upstream_proxy(value)
	if refused then
		return nil, refused
	end
	return normalized or value
end

o = s:option(Value, "upstream_no_proxy", translate("Bypass proxy for"), translate(
	"Comma-separated hosts the gateway reaches without the proxy, exported as NO_PROXY. List the router's own LAN so a dashboard reached over the LAN is never looped through an upstream proxy."))
o.datatype = "string"
o.placeholder = "192.168.1.0/24,127.0.0.1"
o.validate = no_proxy_bounded

-- The two Antigravity project onboarding retries. antigravity_project.go
-- reads ONBOARD_MAX_ATTEMPTS and ONBOARD_RETRY_DELAY_MS from the environment,
-- 0 means the gateway's own numbers, and the init script exports each only as
-- a whole number of at most four digits (attempts) or seven (milliseconds) —
-- a wider or non-numeric value is dropped back to 0, which exports nothing.
-- numeric_cap is the same bound, so the page stores only what the service
-- reads.
o = s:option(Value, "onboard_max_attempts",
	translate("Project onboarding attempts (ONBOARD_MAX_ATTEMPTS)"),
	translate("How many times the gateway retries a failed project onboarding step. 0 keeps the gateway's own number."))
o.datatype = "uinteger"
o.placeholder = "0"
o.validate = numeric_cap(9999)

o = s:option(Value, "onboard_retry_delay_ms",
	translate("Project onboarding retry delay (ms)"),
	translate("Milliseconds the gateway waits between project onboarding retries. 0 keeps the gateway's own delay."))
o.datatype = "uinteger"
o.placeholder = "0"
o.validate = numeric_cap(9999999)

return m
