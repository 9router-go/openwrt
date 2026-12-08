## Fixed

- `TestPackagesIndexMatchesFiles` checked the `SHA256sum` a feed stanza carries
  for length only, while its own comment promises that "a wrong SHA256sum is
  reported as a corrupt package". Any 64-hex-char value passed, including a
  digest of the wrong bytes — a stanza that does not describe the `.ipk` beside
  it makes every `opkg install` of that package fail with `sha256 mismatch`
  while the unit job stays green. The test now reads the file each stanza names
  and compares its sha256, so the index is proven to describe the artifact in
  the same directory.