### The VM suite's assertion layer is importable again

The QEMU existence check ran at module import, so `sys.exit` fired before any
test could run: the file could not be imported anywhere, and the
`Serial.command` / `command_retry` / `check` assertions had no unit test and
could not get one without QEMU installed. The check now lives in
`qemu_binary()`, which raises `RuntimeError` when the binary is absent and is
called by `main()` — the same message, at the same point in the run, with the
module importable everywhere.
