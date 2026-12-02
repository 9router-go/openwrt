### `make` reads the `VERSION` file before `git describe`

`VERSION` was `?= $(shell git describe --tags --always)`, so on a checkout
without a tag — a pull request branch, a fresh clone — Makefile degraded to the
**commit SHA** and `make ipk-bins` turned that value straight into a release URL:

```
https://github.com/luqman-v1/9router-go/releases/download/v$(VERSION)/9router-go-<goos>-<goarch>
```

A SHA there is a 404 that names neither the wrong file nor the fetch it came
from, which is how it read on the first run of this PR:
`failed to download v66b9010 for dist/ipk-bin/linux-amd64`.

The precedence is now the deliberate order the `VERSION` file was added for:
the file wins, `git describe` is the fallback for a tree without one, and
`VERSION=` on the command line still overrides both to reproduce an older
release. `ipk-bins` also refuses a value containing `/`, `:` or whitespace, and
refuses one that looks like a SHA on a tree with no `VERSION` file, naming the
404 instead of leaving the reader to guess.

Verified on this PR branch: `VERSION` resolves to `1.9.18-exp.6` (pinned), not
`00643a3` (the SHA that failed), and
`releases/tags/v1.9.18-exp.6` exists upstream with the `9router-go-linux-amd64`
asset this build fetches.