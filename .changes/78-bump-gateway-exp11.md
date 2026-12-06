## Changed

- `VERSION` tracks upstream `v1.9.18-exp.11`, so every build and every package
  name the release the gateway actually published. `version.json` stays on
  stable 1.9.17: that manifest is polled on the stable channel, and naming an
  experimental build there offers it to every install.
