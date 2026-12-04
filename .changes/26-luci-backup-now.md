### A "Backup now" button on the LuCI page

An operator who never opens a shell had no backup at all: the page could
start/stop/restart the gateway but never trigger `9router-go-backup`, so
every backup meant SSHing in first.

- The status template posts `action=backup` to the page's existing leaf
  endpoint; the controller runs `/usr/bin/9router-go-backup save` through
  it and answers with the JSON shape the other buttons already consume,
  carrying the helper's own output (the saved path, or the failure
  message) next to the status badge.
- The ACL grants `exec` on `/usr/bin/9router-go-backup`, so rpcd allows
  the command from the page.
- UI-visible only: the device behaviour is unchanged —
  `9router-go-backup save` is the existing code path, shell-harness
  covered.