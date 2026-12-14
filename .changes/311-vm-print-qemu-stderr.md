### A VM failure summary carries QEMU's own stderr

`launch()` tees QEMU's stderr to a file and the only readers were the KVM to
TCG retry: the failure summary printed the serial dump alone, so a QEMU that
died mid-suite, a bad image or a bad accelerator reported serial output that
carries none of the reason. The summary now prints the stderr tail under its
own header, and the handle is closed in the `finally` so the file carries
everything QEMU wrote. `--image /nonexistent` now reports
`Could not open '/nonexistent'` in the summary instead of an empty serial dump.
