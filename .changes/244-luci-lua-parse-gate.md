### Added

- The ipkbuild suite now runs `luac -p` (luac5.1 first, the version the
  package targets) over both packaged Lua members, so a syntax error in the
  LuCI controller or CBI model fails the build instead of shipping with the
  byte-pins green. `tools/ipkbuild`