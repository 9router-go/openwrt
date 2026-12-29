### chore(docs): add the gateway-release workflow row to the README table (#713)

- The README's "What is here" table omitted `.github/workflows/gateway-release.yml`, the workflow that cuts every release tag the gateway dispatches; the table now names the dispatch trigger and the replayed `./scripts/release.sh` path.
- New harness case 9q greps the README for every `.yml` under `.github/workflows` so the table cannot fall behind the workflow directory again.