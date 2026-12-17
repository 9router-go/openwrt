### Configuration

- The LuCI page now refuses a `healthcheck_backoff` above 999999 with an error beside the field, instead of storing a value the watchdog then reads as 0: `9router-go-healthcheck` rewrites anything wider than six digits back to 0, so the page only stores backoffs the quiet window actually honours. 0 stays valid — it is the documented default (probe from the next minute).
