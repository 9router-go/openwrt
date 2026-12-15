### The watcher finds its tracker by title, not by a 100-issue window

`gh issue list --state open --limit 100` returns the newest 100 open issues,
and the tracker is the oldest by construction, so past 100 open issues it
falls outside the window, `EXISTING` answers empty and the daily job opens a
second "Upstream release available" issue — the duplicate the "One tracker at
a time" comment says cannot happen. The lookup now searches
`"Upstream release in:title"`, which GitHub answers without that bound, and a
stubbed dry run with 120 open issues proves both forms.
