### The mode table AGENTS.md promises is now enforced

`TestIpkArchiveLayout` checked member presence only, so nothing read the tar headers: flipping the init script to 0644 shipped unexecuted with every test green. A new `untarGzWithHeaders` helper plus an eighteen-row table assert the 0755/0644 split across both packages, naming the member and both modes when a row fails.