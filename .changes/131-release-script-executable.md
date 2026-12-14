### fix(ci): make `scripts/release.sh` runnable and its GitHub calls authenticated

Every `gateway-release` dispatch failed at **Cut the release** with
`./scripts/release.sh: Permission denied` (exit 126): a Windows checkout
(`core.filemode=false`) had committed the release scripts as `0644`, and a Linux
runner will not execute them. The index now carries `100755` for every
`scripts/*.sh`; the workflow runs `bash ./scripts/release.sh` so a lost mode
cannot block a release again; and `build-ipk.yml` asserts the index modes so a
`0644` commit fails review rather than a release.

The release-existence check also called `api.github.com` unauthenticated, where
a shared runner IP answers 403 and `curl -f` reported it as "no such release".
The workflow step and the `release.sh` preflight now send `GH_TOKEN` when one is
set.
