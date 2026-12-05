# G-SCALE-4 save and tiers: predictions under the plane-model clause, written before the run

Written on 2026-12-05 for the code at 12d1cc9, which adds the plane-model clause (e1bd536), before any saved run. `PREDICTIONS.md` beside this file holds the predictions under the earlier wording and is kept unchanged, so the difference shows. The run, the drags and the restore are as described there. Everything below that is not stated differs from it only where the clause changes the outcome.

## Setup 1: the calibration as stored

The lens, the earlier bench's image pose (posC, stale) and a computer height at 8.50 D with no `plane_from`.

- **S1, in-app save at 8.62 D:** accepted and saved with `plane_from` "gravity", since the stored pose is stale. The `in_app` block also says "gravity". H ≈ 108.1 mm and the spread is about 0.29 %, under the 0.5 % bound.
- **P1, photo at 8.62 D:** **CALIBRATED**. Under the earlier wording this was APPROX, "pose stale"; this is the change.
  - `plane_from` is "gravity" and `pose_stale_reason` is null.
  - `pose_moved_deg` is below 0.5°, measured from S1's `gravity_ref`.
  - `calibration_height` is {run_id gs4s1, focus_d 8.62, plane_from "gravity", spread ≈ 0.0029}.
  - `um_per_px` comes from S1's H.
- **P1b, photo at 8.50 D** (new): the stored image pose still applies to the computer height that has no `plane_from`. So APPROX with "pose stale: moved X.XX°", X > 0.5, as before the clause. The pose is kept, not deleted. `calibration_height.plane_from` is null.

## Setup 2: the phone alone

Reset, the same lens, no pose.

- **S2:** accepted and saved with `plane_from` "gravity", H ≈ 108.1 mm.
- **P2a, photo at 8.62 D:** CALIBRATED, with `calibration_height.plane_from` "gravity".
- **P2b, 8.20 D:** APPROX.
- **P2c, 7.40 D:** UNKNOWN.
- **P2d, autofocus:** the tier follows the focus autofocus reports, as in `PREDICTIONS.md`.
- **Not run:** the 0.51° tilt and a spread over 0.5 %. These stay covered by `LogicTest.inAppHeightAppliesOnlyOnThePlaneModelItWasMeasuredOn` and the twin test.

## Fixtures, with the stored calibration restored

- **Photo** (`photo`, defaults, as `phone_report_photo.json` was taken): status ok. The image block has `calibration_height`: null when the autofocus distance matches no stored height. This photo writes no calibration. It replaces `python/tests/data/phone_report_photo.json`.
- **F, length calibration** (as in `PREDICTIONS.md`): status ok. Its keys equal the twin's `calibrate_len` keys, `image.calibration_height` included. It replaces `phone_report_calibrate.json`. `FRESH` then lists both fixtures for `calibration_height`, and the calibrate fixture for `pose_stale_reason` and `choice`.
