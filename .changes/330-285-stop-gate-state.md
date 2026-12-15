### The health check no longer leaves its failure counter behind on a stopped gateway

The watchdog's stop-gate exits 0 without touching either state file, while
only the success path clears them: a gateway deliberately stopped for an
hour - a backup copy in progress, an operator's `stop` - kept its failure
counter and its backoff expiry, so the next failing run restarted the
gateway after ONE failure instead of THRESHOLD, and the backoff window
suppressed probes for a quiet period the stop should have cleared. The
gate now clears both files before its two exit-0 branches, the same clean
slate the success path leaves.

A shell-harness case per procd spelling (`not running`, `stopped`) writes a
counter reading 5 and a backoff marker a day out, runs the probe, and
asserts neither file survives.