### Fixed

- `fix(init): open_lan and trust_proxy read their default on a non-boolean value`
  instead of a shell arithmetic error. `start_service` reads five booleans, and
  three of them already mapped anything that is not `0` or `1` to the option's own
  default; `open_lan` and `trust_proxy` were the two that went straight into
  `[ ... -eq 1 ]`, so an empty option (a LuCI form that never wrote the select, or
  a hand-edited `option open_lan ''`) answered `[: bad number` on every start and
  took the branch on the error status rather than on a value — the same promise
  docs/OPENWrt.md makes for every boolean option, which these two broke. The same
  error swallowed `trust_proxy 'true'`, the spelling an operator copies out of the
  gateway's own `TRUST_PROXY=true`.