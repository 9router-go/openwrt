### The install banner prints the port the gateway will actually bind

postinst's banner read `option port` raw while the service clamps the same
option to 20130 outside 1-65535, so `option port 99999` printed
http://<router-lan-ip>:99999 while the gateway bound 20130: the operator's
first click failed on a value the package itself had rejected. A 0, a
non-numeric value and a 20-digit spelling printed the same way. The read now
carries the init script's own length-plus-range guard.

A shell-harness block drives the shipped postinst text with each rejected
spelling and asserts the exact `Dashboard :` line the banner prints, plus a
valid port that must survive unchanged.