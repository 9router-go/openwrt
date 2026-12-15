### The suite survives a stolen port between the read and the bind

`free_port()` reads an ephemeral port and closes its socket, so nothing reserved
that port between the read and `serve_dir`'s bind. On a busy host another process
took the window and the suite died with `OSError: Address already in use` after
printing "serving … on 127.0.0.1:<port>" and before the first check, with
nothing torn down. The bind now retries on a fresh port, the bound server is
returned, and the guest is told the port that is really bound.
