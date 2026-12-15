### The dashboard session cookie can now be marked Secure from UCI

The gateway marks the session cookie `Secure` only when
`AUTH_COOKIE_SECURE=true`, and the package had no option to ask for it: an
operator terminating TLS in front of the package's `TRUST_PROXY` pair could
not get a Secure cookie from the package's config. A new
`option auth_cookie_secure '0'` is read with the same arithmetic guard
every boolean option in the init script carries and exports
`AUTH_COOKIE_SECURE=true` when it reads 1, beside the package's other
opt-in exports. The LuCI form carries the matching field.

The export is opt-in on purpose: the gateway sets `httpOnly` and
`SameSite=Lax` either way, and a browser that receives a Secure cookie over
plain HTTP never sends it back, so a dashboard reached over plain HTTP
would see every login fail. Harness cases pin the export for the `1`
spelling and its absence - with clean stderr - for every other one.