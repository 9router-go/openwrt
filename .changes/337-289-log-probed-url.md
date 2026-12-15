### The watchdog's failure line names the URL it probed

The health check's failure line named only the port, so after the host
guard rewrote an unbindable host to 127.0.0.1 the log read the same either
way — the only visible symptom of the fallback firing was invisible — and
on a non-default bind the line could not say which address failed, which is
the difference between the gateway being wedged and the probe aiming at the
wrong address. The line now carries the probed URL, bracketed for an IPv6
literal.

A shell-harness case drives the shipped script with a failing probe and
asserts the recorded logger line, for a rewritten host and for an IPv6
literal.