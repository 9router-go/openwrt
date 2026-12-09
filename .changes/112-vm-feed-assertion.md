### test(vm): prove the served feed instead of asserting True

The feed path's positive branch passed `True` as the check's condition, so no
guest output could ever fail it. Measured on the images CI boots the branch is
also unreachable: 18.06.9 and 23.05.5 both fetch `Packages.gz` (200), both 404
on `Packages.sig` and both drop the unsigned list, so `opkg install 9router-go`
answers "Unknown package" and the else branch runs — with or without
`option check_signature 0`. Nothing then read the index the guest had fetched,
so a served index naming another build (a stale `Filename`, a `Version` from the
previous release, a `Size` that does not match the `.ipk`) reported PASS.

The positive branch now reads opkg's own record of what the by-name install
left behind, and the branch that runs reads the served index back over the URL
`9router-go-feed add` registered and asserts its stanza names the build this
repo shipped. docs/OPENWRT.md's claim about what the suite proves gains the
version record it was missing.