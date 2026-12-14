### fix(postinst): match the keep-set removal as literal paths, not regexes

`conf_write` built `grep -v -e "^$old_dir/db$"` from the operator's own path, and
a data_dir is operator input: a dot in `/mnt/a.b` is a regex any-character, so a
recorded `/mnt/a.b` also matched the hand-written `/mnt/axb/db` keep line and
deleted a sibling directory's archive when data_dir moved. The write path already
matched literally (`grep -qxF`), so read and write disagreed about what a path
is. Both call sites now pass the plain paths and `conf_write` uses `grep -vxF`; a
shell-harness case pins the dot-dir beside its one-character sibling.