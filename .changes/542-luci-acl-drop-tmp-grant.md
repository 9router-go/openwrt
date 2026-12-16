### The LuCI ACL grants only paths a shipped file opens

- Dropped the `/tmp/9router-go-backup.out` read grant from
  `luci-app-9router-go/acl.json`: the controller captures the backup
  helper's output through a pipe, and the overview template reads only
  the pid file and the runtime-version file, so the entry was a read on a
  predictable `/tmp` path nothing reads.
- The shell harness now collects every path the shipped controller and
  overview touch and asserts the ACL's file grants are a subset of them,
  so a grant cannot outlive the code that reads it.