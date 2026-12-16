### Added

- UCI option `router_master_key`, filled once by postinst with the base64 of 32 random bytes; the service exports it as `ROUTER_MASTER_KEY` only in that shape (44 base64 characters decoding to 32 bytes), and the LuCI page carries it as a masked read-only secret field.