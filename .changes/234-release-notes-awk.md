# fix(release): single-quote the tag-matching awk program

The program that lifts the tag section out of CHANGELOG.md was inside a
double-quoted shell string, so the shell rewrote it and every v* tag push
published raw commit subjects instead of the curated notes. It is now
single-quoted with the tag passed through -v.
