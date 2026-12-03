### Python launcher that works on Windows

Every Python call site went through `python3` by name. On Windows that name
resolves to the Microsoft Store app-execution stub, which is on PATH but exits
9009 without running anything, so the shell harness, the QEMU VM suite and the
documented local commands all failed on a machine with two working interpreters
installed. The wrapper therefore adds `scripts/python`, which runs `-V` on
`$PYTHON`, `python3`, `python` and `py` and `exec`s the first candidate that
actually answers.

The `.github/workflows/openwrt-vm-test.yml` harness and QEMU steps, both Python
docstrings, `AGENTS.md`, `README.md` and `docs/OPENWRT.md` now call
`scripts/python <suite>` instead of `python3 <suite>`. Behaviour is unchanged:
a machine where `python3` already works takes exactly the same path as before,
with one extra `-V` probe.

No interpreter at all now fails closed with a message naming what to install,
instead of the Store stub's unrelated prompt.

`__pycache__/` and `*.pyc` are ignored: importing the suites leaves them behind
and they showed up as untracked output on every verification run.