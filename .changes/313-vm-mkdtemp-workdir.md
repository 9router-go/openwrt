### The VM suite owns a private work directory

Every run shared one fixed `$TMPDIR/vm-9router-go`, so two concurrent runs
overwrote each other's diagnostic stderr file and the directory accumulated
dumps between runs — the file a diagnosis read could be the other run's. Each
run now takes a `vm-9router-go-<random>` directory and removes it in a
`finally`, after the summary and the QEMU stderr tail have been printed.
