### The LuCI backup action can read its own tmp file

- The backup action `fs.readfile` and `fs.unlink` of
  `/tmp/9router-go-backup.out`, but acl.json granted no tmp path, and the
  readPaths ratchet matched only a literal double-quoted absolute path — a
  variable path was invisible to it. On a LuCI whose filesystem access is
  rpcd-mediated the read was denied, so Backup answered ok true with an empty
  message while the backup itself succeeded. The ACL now grants
  `/tmp/9router-go-backup.out`, and the ratchet resolves a `readfile`/
  `unlink` identifier argument to the constant it is assigned in the same
  file, so every argument, literal or constant, must appear in acl.json.