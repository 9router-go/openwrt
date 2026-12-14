### A release whose assets are still uploading is filed as pending

When a channel was behind but its assets were not fetchable yet — upstream
announcing a release before both binaries finish uploading — the script reset
the channel to current and fell into the both-current branch, which closed the
tracker and commented that both channels were current while upstream was
ahead. The daily schedule then closed and reopened the issue inside every
upload window.

The skipped channel is now tracked as deferred, the close branch is gated on
it, and its row is filed marked "(assets pending)": the tracker shows upstream
is ahead and names why the release cannot be packaged yet.