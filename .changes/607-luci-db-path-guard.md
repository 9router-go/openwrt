### The LuCI db_path field refuses a path the keep set cannot follow

- The LuCI `db_path` field accepted any string: a relative value was stored and exported verbatim as `DB_PATH`, resolved by the gateway against its procd cwd (`/`) and left out of the sysupgrade keep set, because postinst's keep_dirs follows only a `/*/*` spelling — the page showed a saved path nothing used.
- The field now applies the same absolute-path rule `data_dir` already carries, with an error naming the expected form, and the empty submission still clears the option so the packaged layout stands.
- The shell harness pins the refusal: a relative or whitespace-carrying submission stores nothing and reports an error, a refusal keeps the stored path, and clearing the field deletes the option.