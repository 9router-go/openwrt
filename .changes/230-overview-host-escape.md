### The LuCI page escapes the Host header it reflects

`overview.htm` interpolated `http.getenv("HTTP_HOST")` into the dashboard link
with a bare `<%= hostname %>`, which LuCI renders unescaped — a crafted Host
reflected onto the admin page. The value is now shape-gated (`^[%w_%.%-%[%]:]+$`)
and rendered with `<%= pcdata(hostname) %>`, and a pin in
`tools/ipkbuild/main_test.go` fails if either half is lost.