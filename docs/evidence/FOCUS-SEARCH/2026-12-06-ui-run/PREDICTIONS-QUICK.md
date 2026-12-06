# The quick focus search: predictions (committed before its run)

The first runs found the card, but each search took about 50 s (Photo 64.5 s from the tap, run 20261206-113245). The search now starts from the last good focus, with 5 steps across ±0.4 D and one settled frame per step. Without a peak there, it runs 9 coarse steps over the lens's range, then 9 fine steps across ±0.75 D. It waits only for the lens to settle.

The run: this branch's build, through the UI. Photo, then Photo again, then Stack, with the focus not set by hand.

| # | Prediction | Pass when |
|---|---|---|
| Q1 | The second Photo's search is quick | its focus_search.pass is "local" and elapsed_ms < 5000 |
| Q2 | Both Photos focus on the card | both peak_diopters within 0.2 D of the Stack peak of run 20261206-112916 (8.40 D) |
| Q3 | The Stack starts quickly | its focus_search.pass is "local" and elapsed_ms < 5000 |

The first Photo's full search is measured, with no prediction.
