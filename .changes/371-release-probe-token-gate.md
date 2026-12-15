### A workflow curl against the GitHub API carries the token

The release probe was the one place a workflow called `api.github.com` itself
rather than through `gh`, and an unauthenticated call is capped at 60 requests
an hour per runner IP shared behind NAT — a 403 read as "no such release" while
the job already held `secrets.GITHUB_TOKEN`. The probe carries it (PR #131); the
new test walks every workflow and fails on any `curl … api.github.com` step
without a token, so the next unauthenticated call cannot land quietly.
