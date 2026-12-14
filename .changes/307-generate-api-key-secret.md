### The two default secrets are generated at install time

The gateway reads `API_KEY_SECRET` and `MACHINE_ID_SALT` from the environment
with hardcoded fallbacks, and the package neither generated nor exported
either: every install ran the published default of both — an API key and a
machine id that are the ones printed in the repository — with no option and no
page to rotate one through.

postinst now fills each once beside `jwt_secret` with the same
generate-once-then-keep shape, the init exports each only when its option is
set, and the LuCI page carries masked fields with `jwt_secret`'s
empty-submission guard so an untouched Save cannot blank a generated secret.
Rotating either is a `uci set` on the option; leaving it empty hands the box
back the gateway's own default.
