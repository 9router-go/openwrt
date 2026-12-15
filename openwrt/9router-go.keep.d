# Paths sysupgrade keeps in its backup tarball ("keep settings").
#
# Without this file the package's state is lost on every firmware flash.
# OpenWrt's default keep set is /lib/upgrade/keep.d/base-files-essential, which
# lists only a handful of /etc files, and /etc/sysupgrade.conf, which ships
# commented out. Neither mentions anything this package owns, so before this
# file existed /etc/9router-go and the database were discarded by sysupgrade
# even when the operator chose to keep settings.
#
# What is listed, and what is deliberately not:
#
#   /etc/9router-go/runtime-version     the marker postinst compares against
#                                       the package version to decide whether
#                                       the runtime copy is current.
#   /etc/9router-go/sysupgrade-data-dir the data_dir and db_path the keep
#                                       pair postinst reconciles into
#                                       /etc/sysupgrade.conf.
#   /opt/9router/db          the SQLite database: every provider connection,
#                            combo and API key. The reason this file exists.
#   /opt/9router/uploads     operator-uploaded media referenced from the
#                            database; useless without it.
#
# /etc/9router-go itself is NOT listed. It also holds backup/, which
# 9router-go-backup fills with up to backup_keep (7 by default) timestamped
# database copies plus the manual save — the largest thing the package writes
# on flash. The sysupgrade backup is staged in /tmp, which is RAM, so tarring
# those copies alongside the rest of the keep list turns a firmware flash on a
# small router into an out-of-memory event: the same argument the paragraph
# below makes for the binary, against the file this package actually grows.
# A scheduled copy is reproducible (`9router-go-backup save` writes a fresh
# one), and postinst re-reconciles the keep set, so nothing else moves.
#
# /opt/9router/bin is NOT listed. It holds a ~52 MB copy of the binary plus the
# downloaded cloudflared, and the sysupgrade backup is staged in /tmp, which is
# RAM. Tarring 52 MB of RAM on a 128 MB router to preserve a file postinst
# reinstalls anyway would turn a firmware upgrade into an out-of-memory event.
# postinst rewrites that copy from the package on the next boot.
#
# A non-default `data_dir` is covered by hand: add it to /etc/sysupgrade.conf.
# postinst warns when it sees one and the warning is not there. The same is
# true of a database moved with `db_path`: the file then lives outside
# DATA_DIR/db, and postinst keeps the directory holding it instead.
/etc/9router-go/runtime-version
/etc/9router-go/sysupgrade-data-dir
/opt/9router/db
/opt/9router/uploads
