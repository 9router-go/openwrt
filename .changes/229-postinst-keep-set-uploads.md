### fix(postinst): append the keep-set pair per path, not per pair

The `/etc/sysupgrade.conf` append was gated on `grep -qxF "<data_dir>/db"`
alone. When an operator's file already carried the db entry but not the uploads
entry, the uploads line was never written: the flash kept the database and lost
every uploaded logo, and no later install repaired it because the db line was
still present. The append now runs a per-path loop — each path is checked and
appended on its own — so a half-written pair is completed and a complete pair is
left alone. Two shell-harness cases pin the half-present pair and the second
install over a complete one.