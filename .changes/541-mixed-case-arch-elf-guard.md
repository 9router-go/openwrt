### The ELF identity guard covers a mixed-case architecture name

`archNameShape` is case-insensitive while the `archELFIdentity` table it feeds
is lowercase-keyed, so an `IPK_ARCHES` value that differed only in case passed
the shape check, missed the table and its payload was never read at all: the
build shipped a package with an unchecked binary under an architecture name
opkg can never match. `validateBinaryForArch` now folds the name to the table's
spelling before the lookup, and the mixed-case rows in
`TestRefusesPayloadForTheWrongArchitecture` refuse a 32-bit payload under
`X86_64` / `AArch64_Generic` while a mixed-case name with the matching payload
still builds.