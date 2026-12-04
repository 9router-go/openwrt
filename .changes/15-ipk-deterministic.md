### `.ipk` archives are reproducible

Two builds of the same tag used to differ byte for byte, so a published release asset could not be re-verified against a local rebuild of that tag, a feed consumer could not cache a `.ipk`, and `diff` between a CI build and a local build reported the build host rather than the package.

- Every tar header the tool writes now goes through one `tarHeader()` function: a fixed `ModTime`, uid/gid 0, and empty `Uname`/`Gname`.
- `ModTime` honours `SOURCE_DATE_EPOCH` when it is set and falls back to Unix 0 otherwise, so a build under reproducible-builds tooling agrees with a rebuild under the same pin.
- Archive members are written in name order, so entry order no longer encodes the order the caller happened to build the list in.
- Package content, the package layout, the `.ipk` container, and the `Packages` index format are unchanged.
- `TestIpkIsReproducible` builds the same package twice with different input mtimes, a different member order, and a different epoch, and asserts the resulting byte streams.