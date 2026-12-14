### A harness case no longer inspects the host's /db

The empty-data_dir case ended with `not os.path.isdir("/db")`, which inspects
the machine running the suite: a host that happens to have a `/db` failed the
case for no reason, and a root run of a genuinely regressed script created
`/db` on the host instead of failing. The case now asserts what it claims — the
retargeted default data dir resolves and no `db` directory appeared beside the
sandbox root — beside the existing exit-code and stderr assertions.