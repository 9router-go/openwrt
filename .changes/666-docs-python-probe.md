### The docs describe the launcher's real Python-3 probe

- `docs/OPENWRT.md` and `README.md` said `scripts/python` runs `-V` on each candidate; the launcher actually runs a Python-3 version gate (`sys.version_info >= (3, 8)`), so a Python 2 that answers `-V` is refused and a Microsoft Store stub is skipped. Both paragraphs now describe the gate and the exit-127 answer.
- The shell harness ratchets both files: each must carry the version-gate wording and no longer claim the launcher "runs `-V`".