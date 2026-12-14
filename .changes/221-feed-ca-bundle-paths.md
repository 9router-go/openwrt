# fix(feed): check all three CA bundle paths postinst knows

The https preflight tested only ca-certificates.crt, so an image carrying
cert.pem or a bundle under /etc/pki was warned about a missing ca-bundle.
All three paths postinst checks are now tested.
