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