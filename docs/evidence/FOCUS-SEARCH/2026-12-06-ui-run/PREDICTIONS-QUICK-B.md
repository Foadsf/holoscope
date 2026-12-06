# The quick focus search, b version: predictions (committed before its run)

Run focus4 (2026-12-06 11:37–11:39) failed Q1 and Q3: every search took the full pass, in 24.6 s, 31.8 s and 30.3 s. Q2 passed (peaks 8.32 and 8.32 D, Stack 8.39 D). Those results stand.

Two causes, both read from that run:
- Within ±0.4 D of the peak, the scores differ by under 5 %, so the quick pass's peak was rejected as flat.
- Every analysis frame (1440 × 1080) also scored a 4 × 4 tile grid while a search ran. Only Surface mode uses that grid.

The change: the quick pass takes its interior peak (LOCAL_FLAT_RATIO 1.0), and only Surface's search scores tiles.

The run: this build, through the UI. Photo, then Photo again, then Stack, with the focus not set by hand.

| # | Prediction | Pass when |
|---|---|---|
| Q1b | The second Photo's search is quick | focus_search.pass is "local" and elapsed_ms < 5000 |
| Q2b | Photos focus on the card | both peak_diopters within 0.2 D of 8.40 D |
| Q3b | The Stack's search is quick | focus_search.pass is "local" and elapsed_ms < 5000 |
