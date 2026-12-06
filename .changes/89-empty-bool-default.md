### An empty boolean option keeps its default instead of taking the wrong branch

`start_service` decided what the service does from `enabled`, `healthcheck` and
`auto_update` with arithmetic tests (`-ne 1`, `-eq 1`) over an unvalidated read,
so an empty operand failed the test and took the branch: an operator who blanked
`enabled` got a started service, and a box that never touched `healthcheck` lost
the once-a-minute probe it is installed with by default — the opposite of what
the absent option means. Each read is now guarded with the `case ''|*[!0-9]*`
shape `port`, `mem_limit`, `nofile_limit` and `auto_update_interval_hours`
already carry, so absent, empty and non-boolean all answer the option's own
default and no shell error reaches the service start. The shell harness's
`config_get` stub can now express an option that is present and empty, and seven
cases assert the default holds for all three options.