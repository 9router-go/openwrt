### ipkbuild refuses an `-arch` name it cannot package

The `-arch` value is a path component, part of the `.ipk` filename and the
feed index's `Architecture` field, and nothing checked its shape: an arch
spelled `../../escaped` built a package outside `-out` (reproduced), a space
produced an unusable filename and broke the feed stanza, and the tool's own
promise that a refused build writes nothing never covered the name.

One regex guard now runs before any `MkdirAll`: letters, digits, `.`, `_`,
`+` and `-`, starting with a letter or digit — the shape every real OpenWrt
architecture name carries. Table rows in the existing wrong-architecture
test refuse `../../escaped`, `..`, `a b`, `x86_64/`, `/x86_64`,
`x86_64//evil`, `arm .`, `-arm`, `_arm` and `arch;reboot` with an error
naming the arch and an empty output dir, and the shipped names still build.