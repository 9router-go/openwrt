## Fixed

- The always-on unit job ran only the packages its step named by hand, so a Go
  package added to this repo later carried tests no job ran — the author who
  ran the one package they touched never learned it was uncovered. The step now
  runs `go test ./...`.
