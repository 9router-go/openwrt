## fix(backup): a failed copy leaves a 0-byte backup that prune counts and restore accepts (Closes #35)

A copy that fails part-way left `data-<stamp>.sqlite` at zero bytes — the exact
name a good copy has — so `do_prune` counted it against `backup_keep` while the
disk stayed full, and `restore` accepted it and reported success over a
truncated database. The copy now goes to a sibling temp name and is moved into
place only on success, the way postinst stages the runtime binary. Harness grew
to 141; RED leaves the partial file, GREEN leaves nothing.