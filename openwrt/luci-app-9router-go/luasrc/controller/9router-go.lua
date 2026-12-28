-- LuCI controller for 9router-go.
--
-- Written for the Lua LuCI that OpenWrt 18.06 and 19.07 run natively (also
-- available as `luci-compat` on 21.02+). This is the tree that works on the
-- oldest release the package supports, so it is the tree the package ships.
--
-- Lifecycle actions go through /etc/init.d/9router-go rather than the gateway's
-- HTTP API so they still work when the gateway is wedged: the init script talks
-- to procd, which does not depend on the process it is asked about. The backup
-- action is the one exception: it runs the packaged 9router-go-backup helper,
-- which stops the gateway itself before copying the database.

module("luci.controller.9router-go", package.seeall)

local fs = require "nixio.fs"

function index()
	if not fs.access("/etc/config/9router-go") then
		return
	end

	local page
	page = entry({"admin", "services", "9router-go"}, cbi("9router-go/main"), _("9router-go"), 60)
	page.dependent = false
	page.acl_depends = { "luci-app-9router-go" }

	-- Leaf endpoint the page's buttons post to. Kept separate from the page so
	-- the form's own Apply behaviour is untouched.
	page = entry({"admin", "services", "9router-go", "action"}, call("service_action"))
	page.leaf = true
	page.acl_depends = { "luci-app-9router-go" }
end

-- Every action name is checked against a fixed table before it reaches
-- shell, so nothing from the request is interpolated into a command.
local ACTIONS = { start = true, stop = true, restart = true, backup = true }

-- The status line the popen'd shell appends, explained at run_backup.
local RC_TAG = "9router-go-backup rc "

local function json_escape(s)
	-- Hand-rolled because the Lua LuCI tree is 5.1, which has no JSON library
	-- and no string.gmatch slot for control characters.
	return (s:gsub('[%z\1-\31"\\]', function(c)
		if c == '"' then return '\\"' end
		if c == "\\" then return "\\\\" end
		if c == "\n" then return "\\n" end
		if c == "\r" then return "\\r" end
		if c == "\t" then return "\\t" end
		return ""
	end))
end

local function trim(s)
	return (s:gsub("^%s+", ""):gsub("%s+$", ""))
end

-- Runs /usr/bin/9router-go-backup save and answers with what it printed: the
-- saved path on success, the failure message otherwise. The output is fixed
-- text from a fixed command, captured verbatim, never request data.
--
-- The capture is a pipe, never a shell redirect onto a predictable /tmp
-- path: rpcd runs this action as root, and a redirect onto
-- /tmp/9router-go-backup.out lets a local user who pre-creates a symlink
-- there have root truncate and write the link's target. The captured
-- output never needed a file.
--
-- The command's exit status rides back on the pipe as a final tagged line,
-- because Lua 5.1's popen close answers only whether the pipe closed and
-- never how the command exited (5.2+ does): without it a failed backup
-- would be reported to the operator as a saved one.
local function run_backup()
	local p = io.popen("/usr/bin/9router-go-backup save 2>&1\n"
		.. "printf '%s%s\\n' '" .. RC_TAG .. "' \"$?\"")
	local raw = p:read("*a") or ""
	p:close()
	local rc = 0
	local cut = raw:find(RC_TAG, 1, true)
	if cut then
		rc = tonumber(raw:sub(cut + #RC_TAG):match("^%s*%d+")) or 0
		raw = raw:sub(1, cut - 1)
	end
	local ok = (rc == 0)
	-- The lock refusal is the helper's one deliberate exit 0: it backs off
	-- quietly so cron says nothing, and says so in its output instead of an
	-- exit code. A backup that did not run is not a success, and the page
	-- colours any non-empty message green beside the status badge — so the
	-- answer has to carry what the operator reads, not the exit status alone.
	if ok and trim(raw):find("another backup is", 1, true) then
		ok = false
	end
	return ok, trim(raw)
end

local function read_state()
	local pid = nil
	local pidtxt = fs.readfile("/var/run/9router-go.pid")
	if pidtxt and #pidtxt > 0 then
		pid = pidtxt:match("^%s*(%d+)")
	end

	local running = false
	if pid and pid ~= "" then
		local ok = os.execute("kill -0 " .. pid .. " 2>/dev/null")
		running = (ok == 0 or ok == true)
	end
	return running, pid
end

function service_action()
	local action = luci.http.formvalue("action")

	if not ACTIONS[action] then
		luci.http.status(400, "bad action")
		luci.http.prepare_content("application/json")
		luci.http.write('{"ok":false,"error":"bad action"}')
		return
	end

	-- backup answers with the helper's own output (the saved path, or the
	-- failure message) instead of the pid: that is the part an operator who
	-- never opens a shell needs to see.
	if action == "backup" then
		local ok, out = run_backup()
		local body
		if ok then
			body = string.format('{"ok":true,"action":"backup","message":"%s"}',
				json_escape(out))
		else
			body = string.format('{"ok":false,"action":"backup","error":"%s"}',
				json_escape(out))
		end
		luci.http.prepare_content("application/json")
		luci.http.write(body)
		return
	end

	-- Lua 5.1's os.execute returns the raw system() status (0 on success);
	-- 5.2+ returns true. The same test run_backup and the pid probe use.
	-- The init script's verdict is what the page paints: a stop that failed,
	-- a start procd refused or a verb rc.common rejects on this release all
	-- answer non-zero here, and answering ok:true for any of them told the
	-- operator the action worked. run_backup checked rc from the start; the
	-- lifecycle branch threw it away.
	local rc = os.execute("/etc/init.d/9router-go " .. action .. " >/dev/null 2>&1")
	local ok = (rc == 0 or rc == true)

	-- The init script returns before procd has finished spawning: it truncates
	-- the pid file before the instance starts, and the launcher writes the new
	-- pid only after exec, so the first read after a start or restart lands in
	-- the truncate window and answers the stopped state for a gateway that is
	-- coming up. Retry briefly for the pid the launcher is about to write; a
	-- start the init script refused has no launcher coming, and a stop keeps
	-- the immediate answer, because a stopped gateway has no pid to wait for.
	local running, pid = read_state()
	if ok and action ~= "stop" then
		local waited = 0
		while not running and waited < 5 do
			os.execute("sleep 1")
			waited = waited + 1
			running, pid = read_state()
		end
	end

	local body
	if pid then
		body = string.format('{"ok":%s,"action":"%s","running":%s,"pid":"%s"}',
			tostring(ok), action, tostring(running), pid)
	else
		body = string.format('{"ok":%s,"action":"%s","running":%s,"pid":null}',
			tostring(ok), action, tostring(running))
	end

	luci.http.prepare_content("application/json")
	luci.http.write(body)
end
