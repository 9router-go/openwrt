### Rotate the dashboard session secret from the LuCI page

`jwt_secret` is the one option `/etc/config/9router-go` ships that the LuCI
form never exposed, so an operator who believed the secret leaked had to
reach for a shell and a `uci set` command to replace it. The page now
carries it as a masked field; replacing it signs out every open session,
which is the point of offering it.

The ipkbuild suite reads the option list from the config the gateway
package ships and fails when any option has no form field, so the next
option added without a field fails the build instead of silently living
in the config file only.