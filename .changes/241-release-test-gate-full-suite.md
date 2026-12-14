### Fixed

- The release path's only test gate now runs `go test ./...`, `gofmt -l .`
  and `go vet ./...` instead of one package, so a `v*` tag build exercises
  `internal/changelogfrag` and the two gates the Definition of Done lists.
  `.github/workflows/build-ipk.yml`