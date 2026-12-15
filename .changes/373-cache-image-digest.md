### A cache-restored OpenWrt image is verified before it boots

The download step's cache-hit branch returned "present from cache, skipping
download" before any digest check, and the cache step above restores exactly
those filenames — so a poisoned or truncated cache entry was booted unverified,
on a job whose header promises "verified before boot". The cache-hit branch now
runs the same `sha256sum -c` against `images.txt`'s digest the download branch
runs, and a poisoned file fails the step instead of the guest.
The cache branch pins the decompressed image's own sha256, not the archive's:
the cache restores `.img` files, so the list carries two digests per image
(gz for the download branch, img for the cache branch).
