# G-SCALE-0 (d) with settled samples: predictions for the next bench

Written on 2026-12-05 for the code at 8bc56f6 (gate amended 4233a3c, 4f38483 and 660fb0d), before any phone run of this code. The next bench the owner sets up is held out. Every earlier bench is training data, and the second bench is already seen for (d). Nothing positional carries over: every focus value below comes from that bench's own reference search. Dry runs only: nothing is written to the calibration. The file is read before and after (SHA-256), and the two must match. A miss is a FAIL, with its numbers.

## What changed

The FAIL on the second bench (`../2026-12-05-focus-check/`, diagnosis in its `DIAGNOSIS.md`) came from samples scored before the lens had settled at the step. Every sweep (the check, and the focus search) now works like this:

- A sample counts only from a frame matched by sensor timestamp to its own capture result. That result must arrive at least two results after the step's request, report LENS_STATE STATIONARY, and report a focus within 0.03 D of the step plus the sweep's start offset.
- A sample's position is the focus that result reports.
- A step with no such frame within 1.0 s is dropped. The check needs 9 of its 11 steps.
- The reference search covers the lens's own range: 21 steps over 0 D to the minimum focus distance, then 11 steps over ±0.5 D around the best of them. A best sample at either end of a sweep is no peak. At an end of the lens's range, that is flagged (`at_range_end`, with a warning).

## Checked before the phone

- **Unit tests (`LogicTest`):**
  - the settled-sample boundaries: one result too soon, MOVING, 0.031 D off, no focus reported;
  - 9 of 11 steps still judged, 8 of 11 refused;
  - the fine range clamped to the lens's range;
  - the best coarse step;
  - an end of the sweep is no peak, and the range-end flag.
- **Training data:**
  - The second bench's reports hold no per-sample result, timestamp or lens state. The fix cannot be replayed on them.
  - What the fix assumes is checked on the first bench's focus stack (`docs/evidence/CAPTURE-MODES/2026-12-05-topo-modes/report_tstack1.json`). Each 0.67 D step reported STATIONARY at exactly the requested focus, 314–336 ms after the request, well inside the 1.0 s limit. The 0 D step reported 0.032 D, which the 0.03 D tolerance rejects.
- **Twin** (`results-twin/G-SCALE-0/2026-12-05-settled-search/`; not a phone measurement), the run below on sim3d with manual focus reported exactly (sim3d `CHANGES.md`, 2026-12-05):
  - Reference: 5 searches peaked at 9.150–9.197 D, against the twin's true sharp setting of 9.176 D. Every step was kept (21 coarse, 11 fine).
  - Positive at D_c = 9.15 D: 10 of 10 passed, with 11 steps each. The SD of peak_d was 0.0014 D.
  - Negative control at D_c ± 0.30 D: both refused with "no focus peak within ±0.30 D of …".
  - The twin's lens does not move, so every frame is settled at once. The twin checks the flow, the fit and the reported fields, not the settle timing.

## The run

1. **Reference:** a `focus_search` without `lo`/`hi`. D_p is its peak, and D_c is D_p rounded to 0.01 D.
2. **Positive:** 10 runs of `focus_check --ef focus_d D_c --ef d_cal D_c`.
3. **Negative control:** `focus_check` at D_c − 0.30 D and at D_c + 0.30 D, each against itself (d_cal = focus_d).

## Predictions

- **Sampling:**
  - The reference's coarse pass keeps at least 19 of its 21 steps. Its 0 D step is likely to be dropped, as in tstack1.
  - Its fine pass keeps at least 10 of its 11 steps.
  - Every check keeps at least 10 of its 11 steps.
- **Reference:**
  - `at_range_end` is false, and D_p is a peak inside the lens's range.
  - `search_ms` is at most 20 s.
- **The first-sample effect is gone.** On the second bench, all 13 sweeps had a first sample within 3 % of the score at the starting setting. Here, at most 3 of the 10 positives may have their first kept step within 3 % of their centre step's score.
- **Positive:**
  - Every run has status ok, and a fitted parabola that opens downwards.
  - The SD of peak_d over the 10 runs is at most 0.015 D. This is the bound the second bench failed, unchanged.
  - At least 9 of 10 pass. D_p comes from a fine pass of 0.1 D steps and a three-point vertex, so a refusal is possible if that vertex lies more than SHARP_TOL · D_c (about 0.035 D at 7 D) from the check's own peak. All refusals are reported.
- **Negative control:** both runs fail (pass false), with "not sharp at …" or "no focus peak within ±0.30 D of …".
- **Restore:** the calibration's SHA-256 is unchanged.

## Not measured until then

The passing case of G-SCALE-0 (d) on the phone stays NOT MEASURED until this run. Twin results do not count as phone measurements.
