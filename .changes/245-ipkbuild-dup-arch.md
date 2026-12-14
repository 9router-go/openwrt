# fix(ipkbuild): refuse an architecture named twice on -arch

Two entries with one arch name built twice into the same directory, the
second .ipk overwrote the first, and the Packages rewrite hid it. A repeated
name is now refused before anything is written.
