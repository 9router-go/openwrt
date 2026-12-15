### A malformed `backup_time` is refused beside the field instead of dropped

- `backup_time` had no `o.validate`, so a typo such as `24:00` was dropped in
  `o.write` and Save reported success with the field silently reverting — the
  same "typo reads like an absent option" silence `log_format` and
  `mem_limit` already refuse. The field now carries `o.validate`, which hands
  the form the message shown beside it; the shared HH:MM helper backs both it
  and the write guard, so a generation that calls `write` directly still
  stores nothing.
- The shell harness asserts the ERROR conjunct on the `24:00` case, and the
  Go pin requires `o.validate = function` inside the backup_time block,
  bounded at the next `s:option(` so a later field's validate cannot answer
  for it.