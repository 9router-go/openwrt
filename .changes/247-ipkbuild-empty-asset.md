# fix(ipkbuild): refuse a zero-byte packaging asset instead of shipping it

read() returned an empty file as-is, so an empty control.in fell back to the
hardcoded identity fields and an empty 9router-go-feed shipped. One check in
read() now refuses it, naming the asset.
