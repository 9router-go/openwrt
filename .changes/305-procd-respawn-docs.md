### The respawn sentence matches the shipped two-argument form

The doc claimed procd "respawns a crashed process up to 5 times per hour and
then stops trying". The shipped init sets `respawn 3600 5` — the two-argument
form, because the third `retry` argument does not exist on 18.06 — which means
procd restarts at five-second intervals for as long as the process keeps
crashing. The sentence now says that, and names what bounds the loop (the
health check's throttle and the port, host and mem_limit clamps) instead of
promising a give-up that never happens.
