### The release-notes step no longer carries a second fragment order

`release.yml` re-implemented the fragment order in shell (`cut -d- -f1 | sort -rn`)
beside `internal/changelogfrag`'s `naturalLess`, and the two disagree: a non-numeric
name sorted last where the Go renderer put it first, an empty fragment was included, and
a path with a space corrupted the `cut` so the entry never reached the notes at all.
The block was also unreachable — `scripts/release.sh` folds and deletes the fragments
before it cuts the tag, so on a tag push `.changes/` is empty. The fallback is deleted;
the curated section and the commit log still cover the only release path.