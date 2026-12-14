### `DB_PATH` is now a UCI option, and postinst keeps the directory holding it

The gateway resolves the database through `DATABASE_URL` and then `DB_PATH`,
with `DATA_DIR/db/data.sqlite` as the default, and it creates the directory
holding the file itself. On OpenWrt neither had a UCI surface, so an operator
with a USB mount could not keep the database off flash — and a hand-edited
wrapper left postinst archiving `/opt/9router/db`, a path nothing wrote,
while the live database sat outside every keep set. The new `db_path ''`
option is exported as `DB_PATH`, and postinst derives the sysupgrade keep
pair through one helper: the directory holding `db_path` when it is set and
`DATA_DIR/db` otherwise, beside the uploads directory. The record in
`/etc/9router-go/sysupgrade-data-dir` now holds the `data_dir` and the
`db_path` it came from, so a `db_path` that moved replaces the directory it
left and an older single-line record still derives its own pair.