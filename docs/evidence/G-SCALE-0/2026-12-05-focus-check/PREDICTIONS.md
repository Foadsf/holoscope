# G-SCALE-0 (d) on the phone: predictions, written before the run

Written on 2026-12-05 for the code at 5ad900f (gate 2fe58fa, estimator amended 59e5bb1), before any phone run of the focus check. Dry runs only: nothing is written to the calibration. The file is read before and after (SHA-256 prefix CC40538069E8B858), and the two must match. The phone is on the temporary bench, with the card under it. The stored calibration has its computer height at 8.50 D and the earlier bench's pose.

## The run

1. **Reference:** a `focus_search` (6–10 D, 21 steps) gives the card's peak D_p. The checks below use D_c = D_p rounded to 0.01 D.
2. **Positive:** 10 runs of `focus_check --ef focus_d D_c --ef d_cal D_c`.
3. **Negative control:** `focus_check` at D_c − 0.30 D and at D_c + 0.30 D, each against itself (d_cal = focus_d). These are defocused settings that a calibration could have been made at.
4. **Stored setting:** a manual `photo` at 8.50 D, the stored calibration's setting. Its own check runs before the shot.
5. **Fixtures:** one positive report becomes `phone_report_focus_check.json`, and a default `photo` becomes `phone_report_photo.json`.

## Predictions

- **Reference:** D_p is about 8.6 D, as on the dry runs of G-SCALE-4 (8.62 D), unless the temporary bench moved.
- **Positive:**
  - Every run has status ok, with 11 steps and a fitted parabola that opens downwards.
  - The SD of peak_d over the 10 runs is at most 0.015 D: G-HEIGHT-3's per-cell scatter was 0.018 D for a single cell, and the centre box pools far more pixels.
  - At least 9 of 10 pass. A false refusal is possible if the card's true peak lies near D_c ± 0.043 D, since D_p comes from a coarse 0.2 D search. All refusals are reported.
- **Negative control:** both runs fail (pass false), with "not sharp at …" or "no focus peak within ±0.30 D of …". The card's peak lies 0.30 D from each bracket's centre, at or past its end.
- **Stored setting (8.50 D):**
  - The photo's `focus_check` fails if D_p − 8.50 > 0.0425 D (expected: D_p ≈ 8.6), with "not sharp at 8.50 D: best focus …" and an offset near D_p − 8.50.
  - The tier is APPROX. Its reason is "pose stale: …", because the stale pose comes first in `Plane.demoteReason`. The failing check is recorded beside it.
- **Restore:** the calibration SHA is unchanged; there is nothing to restore.
