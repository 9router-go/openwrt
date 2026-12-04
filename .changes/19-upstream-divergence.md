### Upstream dropped the OpenWrt tree; this repo is the sole owner

`AGENTS.md` claimed the packaged scripts were byte-identical to upstream
`main` and told contributors to upstream their fixes. Upstream deleted that
tree in #1776 — `origin/main` has no `openwrt/` path at all. §3 now states
this repo owns every packaged script, names the two deliberate divergences
from `a44b7164^` (the dead-feed default in `9router-go-feed`, the
release-page error in `postinst`) so they are not restored as drift, and
replaces the upstreaming rule with "name the script you changed and why".
Docs only; no gate moves.