### fix(postinst): strip trailing slashes from data_dir before using it

Only an empty data_dir was normalised, so `/opt/9router/` read as a custom
directory: postinst appended `/opt/9router//db` beside the keep.d drop-in,
recorded a non-default value, and the next install with a plain `/opt/9router`
found the two dirs different and churned another pair. Trailing slashes are now
stripped in a bounded loop (a length guard keeps a lone `/` from becoming the
empty string the default branch owns), so every spelling of a directory is the
same path. Two shell-harness cases pin the slashed custom dir and the slashed
default.