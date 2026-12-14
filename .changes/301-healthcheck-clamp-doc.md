### A stored `0` is clamped, not a described mechanism

The healthcheck paragraphs explained a restart on every failed probe and a `wget -T 0` hang, but both values are clamped in the shipped script before either comparison runs — a stored 0 produces neither. Each paragraph is now one line: 0 (or any out-of-range value) is read as the shipped 3 / the shipped 5.