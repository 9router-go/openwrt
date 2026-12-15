### A big-endian payload no longer passes the architecture guard

e_machine was read as a little-endian u16 without checking EI_DATA, so a big-endian
payload with the right class and machine built a package that died at exec with
"Exec format error" — the guard had validated a byte-swapped number. The comment
above `elfIdentity` already claimed every packaged architecture is little-endian;
`validateBinaryForArch` now checks it, requiring ELFDATA2LSB (1) and naming the byte
in the rejection.