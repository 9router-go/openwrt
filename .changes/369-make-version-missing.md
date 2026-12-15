### `make version` answers `(missing)` instead of a raw error

The diagnostic target read `VERSION` and `version.json` with unguarded
substitutions, so a missing file printed `cat: VERSION: No such file or
directory` and an empty field while the target still exited 0 — a green-looking
`make version` on a tree a release could not be cut from. Each read now answers
`(missing)`, and the output is unchanged when both files are present.
