### fix(backup): refuse a zero-byte backup instead of restoring it

`do_restore` checked only existence (`[ -f "$in" ]`), and a zero-byte file is
exactly what a copy that ran out of disk leaves behind: restore moved it over the
live database, exited 0 and printed 'restored' — the running gateway left on an
empty database with nothing anywhere saying so. A backup now has to carry bytes
before anything is staged: `[ -s "$in" ]` exits 1 with
`"$in is empty, not restoring"`. The docs record the refusal and a shell-harness
case pins the live database byte-identical after a refused zero-byte restore.