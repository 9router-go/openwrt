### The backup lock backs off when its pid file is not written yet

- `take_lock` published the lock with `mkdir` but wrote the holder's pid after it, so a second run in that window read an empty pid, called it dead and stole a live lock — two copies on one target, and the loser's EXIT trap removing the winner's lock. The lock is now stolen only when the pid file exists and its pid is dead; a missing or empty pid file backs off (exit 0) for the holder that is still starting.
- The harness adds `a lock with no pid file backs off and touches nothing`.
