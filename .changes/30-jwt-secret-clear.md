## fix(luci): an untouched Save no longer blanks the session secret

The LuCI page's `jwt_secret` field is a CBI password input, so an untouched
Save submitted empty and the base write stored the empty value over the secret
postinst generated — signing out every dashboard session, and repeatedly, on
every restart. The field's write now keeps the stored value when the
submission is empty; typing a value still replaces it.