### A failed $PYTHON pin is reported instead of silently replaced

`scripts/python` loops over `$PYTHON`, `python3`, `python` and `py` and execs
the first candidate whose probe passes. When the operator pinned `$PYTHON` to a
venv interpreter and that probe failed, the loop continued with no output, so
they silently got a different interpreter and every later failure was reported
against the suite rather than the pin. A failed `$PYTHON` now names the value
that did not run before the fallback continues.
