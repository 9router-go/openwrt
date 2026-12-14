### `BASE_URL` is now a UCI option, exported only as a checked http(s) origin

The gateway reads `BASE_URL` directly and its `ssoBaseURLRequired` logic
makes the `oidc` start and `saml` acs flows refuse the request when it is
unset and the request did not arrive over TLS, so an operator whose
dashboard origin is plain-LAN had no reachable SSO login. The new
`base_url ''` option exports `BASE_URL` when it is a non-empty `http://` or
`https://` value carrying the host charset the `host` option uses — a
whitespace-carrying value, a path, a scheme-less host or a non-http(s)
scheme exports nothing and is logged naming the value — with a LuCI field
and a docs section beside it.