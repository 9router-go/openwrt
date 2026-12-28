### chore(docs): name all six kiri releases in the AGENTS.md command comment (#712)

- AGENTS.md's kiri command comment named four releases while `scripts/openwrt-kiri-test.sh` boots six; the comment now names the same six releases the script's `VERSIONS` default carries.
- New harness case 9p greps the comment against the script's `VERSIONS` default so the two cannot drift apart again.