# fix(ipkbuild): reject a -version that cannot name a file

A version carrying a separator or `..` packaged an artifact the feed index
named as something else, so opkg downloaded a file that did not exist. The
shape is now checked before anything is read or written.
