### ipkbuild names the real runtime-copy path

The package docstring said postinst copies the binary to
`/opt/9router-go/bin`. The real target is `$data_dir/bin` — `postinst:68`
and the wrapper's `:34` carry it, and `docs/OPENWRT.md` names
`/opt/9router/bin`. The stale path appears nowhere else in the tree, and a
maintainer reading the one tool that owns every artifact seeded the wrong
path from the comment explaining its layout. Names the two files that
carry the real path so the next reader lands on them.