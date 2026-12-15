### The OpenWrt VM job states its own budget

The job's header claims ~25 minutes and its boot step is bounded at 40, but the
job itself set no `timeout-minutes`, so a hung harness, QEMU or cache step ran
to GitHub's 360-minute default — six runner hours on a half-hour job. The job
now carries `timeout-minutes: 45`, and a test requires the bound at the job
level, where a step's own `timeout-minutes` cannot stand in for it.
