### A charset-refused host is logged distinctly, naming the fallback

- The charset guard refuses any byte outside letters, digits, dot, colon
  and hyphen, then empties host — so a hostname with an underscore (a legal
  DNS label the runtime resolves) is refused and the service silently binds
  every interface, the opposite of the LAN-restricted bind the operator
  configured, with no log line separating a refused legal hostname from a
  value no parser would read. The service now logs
  `host '<v>' is refused by the charset test, using '' (all interfaces)`,
  the health check logs the same refusal naming its loopback fallback (it
  was silent), and the LuCI page's inline error names the charset test
  instead of claiming the value is not an address the gateway can bind,
  which is false for a legal hostname. An underscore hostname is still
  refused rather than allowed through.
- The harness pins all three surfaces: the init exports no HOST and logs
  the distinct line naming the all-interfaces fallback, the probe falls
  back to loopback and logs its line naming 127.0.0.1, and the page refuses
  with an error naming the charset test.