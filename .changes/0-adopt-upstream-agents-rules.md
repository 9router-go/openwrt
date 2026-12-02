### Adopt upstream AGENTS.md rules; fix the red CI

- **`AGENTS.md` (new).** Manual for this repository, written from its own files
  rather than copied from upstream's: scope boundary (this repo *packages* the
  gateway, it never builds it), the 18.06 userspace floor, the
  binary/runtime-copy split, the `sysupgrade` keep set, a file-risk table,
  Golden Rules (MUST / MUST NOT), Definition of Done, a landmine table, and an
  explicit review checklist. It records which upstream sections apply
  (§4, §4.F, §4.G, §7, §8) and which do not (§1 references, §3 provider
  isolation, §5 Svelte, §6 dashboard/SPA).
- **`openwrt-vm-test.yml`: removed the web build.** The job ran
  `cd web && bun install --frozen-lockfile && bun run build`; there is no `web/`
  tree in this repository, so every run failed at that step (run #46780124765,
  `cd: web: No such file or directory`). The step was inherited from upstream's
  copy of the same workflow, which builds the gateway — this repo only packages
  its release artifacts. Added a fast `gofmt`/`go vet` gate before the
  25-minute VM boot so an unformatted or non-compiling `tools/ipkbuild` edit
  fails in seconds.
- **`openwrt/control.in`: restored the identity fields.** The file was empty, so
  both packages shipped with `readMetadata`'s defaults and the "no placeholder
  maintainer" guarantee `tools/ipkbuild` documents was not actually held.
  `TestControlIdentityFields` reads the shipped control file and fails if the
  fields are lost; verified failing with the template emptied and passing with
  it restored.
- **`VERSION` (new).** `docs/OPENWRT.md` and the workflow both read a `VERSION`
  file that did not exist in the tree, so a fresh clone could not run either
  documented command. It now carries the gateway release the packages name
  (`1.9.18-exp.6`, the current experimental pre-release; `make ipk-bins`
  downloads its `9router-go-linux-<arch>` assets).
- **`.changes/` + this note.** Adopted upstream's changelog-fragment model.
- **Docs.** `docs/OPENWRT.md` no longer documents `.github/workflows/
  opkg-feed.yml` or "the release workflow", which do not exist here; the local
  VM run command explains what `--version` means. `README.md` links `AGENTS.md`.