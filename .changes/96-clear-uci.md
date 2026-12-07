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