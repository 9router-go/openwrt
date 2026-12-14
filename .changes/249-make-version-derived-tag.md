### `make version` prints the tag this tree cuts

The third line ran `git describe --tags --always`, so it printed HEAD's describe
rather than the tag the `VERSION` file names: `tag derived: v1.9.18-exp.6-125-g44b0eaf`
beside `VERSION: 1.9.18-exp.11`, two releases in one output. `--always` cannot fail,
so the `|| echo '(no tag)'` fallback was dead in addition to being misleading. The line
now prints `v$(cat VERSION)` — the tag `scripts/release.sh` cuts and `release.yml`
verifies.