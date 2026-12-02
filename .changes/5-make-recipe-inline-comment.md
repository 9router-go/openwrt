### A `#` inside a `make` recipe is executed, not a comment

The asset guard's explanation was written as `#` comment lines *inside* the
`ipk-bins` recipe. `make` hands every backslash-continued recipe line to the
shell verbatim, so those lines were executed: the build printed its own comment
as output and then failed on the first word. That is what the last CI run of
this PR showed (`# catch \`linux/amd64\` — a GOOS/GOARCH pair that has no asset …`
printed into the log, then exit 2).

The explanation now sits above the target, where `#` *is* a Makefile comment;
the guard's own error messages carry what an operator needs to see. The recipe
was audited for the same mistake elsewhere and is clean.

Guard re-verified against the real recipe text, 9 inputs: the three published
asset names and both accepted path forms pass; `linux/amd64`, `linux-arm`,
`linux-mipsle` and `linux/mipsle` are each rejected with the message naming the
asset-name-vs-`GOOS/GOARCH` contract.