- **`scripts/python` no longer recurses when `scripts/` is on `PATH`.** The
  launcher's candidate list contains `python`, and the launcher itself is named
  `python`, so with `scripts/` on `PATH` the probe resolved that candidate back
  to the launcher and `exec`'d it: no interpreter was ever run and the process
  never terminated — a hang, not a failure. It now skips a candidate whose
  directory and name match the script before probing it, so the honouring
  `PATH` form terminates: `py` is found and used, and a machine with no working
  interpreter exits 127 with the install message instead of hanging. Found by
  running the pre-fix script with `PYTHON` pointing at the launcher itself:
  exit 124 (timeout) before, 127 after. The harness docstring no longer advises
  calling `python3` after putting `scripts/` on `PATH`, which was the broken
  form.
