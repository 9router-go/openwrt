# fix(ipkbuild): reject a -base-url carrying whitespace

The URL was interpolated into the line-oriented Packages index verbatim, so a
newline injected a stanza opkg reads as a second package. Space, tab, CR and
LF are now refused before anything is written.
