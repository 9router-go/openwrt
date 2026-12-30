### chore(ci): bound release.yml's verify and publish jobs like every other workflow (#714)

- release.yml's verify and publish jobs named no timeout-minutes, so a hung publish burned runner time up to GitHub's 360-minute default; verify is bounded at 10, publish at 20, matching the sibling workflows' budgets.
- Harness case 9p lints release.yml: every runs-on job must name timeout-minutes (the reusable-workflow call job is exempt — the schema refuses the key there) and pins the two bounds.