### `@VERSION@` is substituted in every control member, not just postinst

`withVersion` covered the main package's postinst only, so a `prerm` or the LuCI
postinst that wanted the version shipped the literal token — the landmine AGENTS.md
names, because nothing downstream fails on a leaked placeholder. Every control-archive
member of both packages now goes through the substitution, and a table appends the
placeholder to `prerm` and the LuCI postinst and fails on any occurrence left behind.