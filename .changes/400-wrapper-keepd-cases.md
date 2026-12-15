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