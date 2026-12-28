### fix(backup): strip a trailing slash from data_dir like postinst does (#708)

- `9router-go-backup` now runs the same length-guarded trailing-slash strip loop postinst carries before it builds the db and uploads paths, so `option data_dir '/opt/9router/'` no longer yields `<dir>//db/data.sqlite` and `<dir>//uploads` paths that disagree with the stripped keep pair postinst records.
- New harness case 8l runs the retargeted helper against a trailing-slash `data_dir` both with and without the database present and asserts no doubled slash reaches the refusal, WAL, or media-archive lines.