### The Layout block states the backup path's flash cost and prune rule

The layout table listed `/etc/9router-go/backup/  database backups` with no note
that it is flash-resident or how it is pruned, so the wear decision was made
from a bare row. The block now names the location, the per-copy size and the
rule: scheduled runs prune to the newest `backup_keep` copies, the manual
`save <file>` target is never pruned.