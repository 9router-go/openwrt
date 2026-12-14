### The first-boot login guard is described correctly

`docs/OPENWRT.md` claimed a fresh install accepts the well-known default
password only from the router itself, without naming why a remote login is
refused. The paragraph now states the shipped behaviour: with
`initial_password` empty the gateway keeps its built-in default and refuses a
remote session with "Default password must be changed" until the password is
changed from the router's own loopback, and setting `initial_password` provides
the first password — `INITIAL_PASSWORD` is exported at every start, not only
before the first one.