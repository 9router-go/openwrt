### The LuCI backup action no longer writes root's output through a predictable /tmp path

The dashboard's Backup now button redirected the backup helper's output
through `/tmp/9router-go-backup.out`: rpcd ran the helper as root with a
shell redirect onto that predictable path, so a local user who pre-created
a symlink there had root truncate and write the link's target. The action
now reads the helper's stdout through `io.popen` directly - the captured
output never needed a file - and `BACKUP_OUT` is gone.

The command's exit status rides back on the pipe as a final tagged line,
because Lua 5.1's popen close answers only whether the pipe closed and
never how the command exited: the ok flag that separates a reported saved
path from a reported failure message survives the change on the oldest
supported Lua.

A shell-harness case runs the shipped controller with the predictable path
pre-created as a symlink to a sentinel and asserts the sentinel is
untouched after `action=backup`.