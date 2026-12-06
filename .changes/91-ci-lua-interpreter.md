## Fixed

- The shell harness's LuCI CBI cases skipped in CI because the job that runs them
  installed no Lua interpreter, leaving the LuCI page pinned only by a string
  grep — which cannot see a syntax error. The job now installs `lua5.1`, so the
  15 CBI cases parse the shipped `main.lua` on every run. A stray paren that
  makes the page 500 on open now fails the build instead of shipping.
