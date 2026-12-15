### The README gate job survives a runner with no Lua

The §5e controller section was gated only on the packaged controller file while §5d probed PATH for an interpreter, so a runner with no Lua reached `subprocess.run([None, ...])` and the harness died before its case summary. The section now carries the same probe: SKIP with a named reason, and the run still ends in the `N/N passed` line the README step greps for.
