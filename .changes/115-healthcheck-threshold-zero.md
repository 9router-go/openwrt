- the health probe bounds `healthcheck_threshold` with a floor: zero passed
  the shape and magnitude guards, and the restart compare is `fails -ge
  threshold`, so a single failed probe restarted the service — and every
  failing probe after it, once a minute, on a box that was never wedged.
  The packaged 3 is the answer.