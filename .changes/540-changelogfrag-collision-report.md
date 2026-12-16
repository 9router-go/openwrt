### A colliding fragment number is reported beside a colliding body

`duplicateFragmentErrors` returned from inside the entry loop on the first
duplicate body, so a `.changes/` tree that collided on both kinds at once
reported only one: the operator renamed a file, re-ran the release, and met the
second collision at the tag step - after the version had already been bumped.
The loop now collects the body collision and keeps scanning, and a test case
pins both collisions arriving in one report.