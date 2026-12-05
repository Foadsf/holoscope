# G-SCALE-4: saving an in-app calibration on the phone, and the tiers after it

**Run.** 2026-12-05 09:02–09:03, on the temporary bench. The owner allowed overwriting the phone's stored calibration for this test, in this session. The debug build of #57 (code at 7e9daac). The phone lock was held for 1 min. The battery was at 39.2 °C before and after, just under the 40 °C limit (the phone was warm from the previous user). Rotation was 1/0 before and after. The predictions were written and committed before the run:

- `PREDICTIONS.md` under the earlier wording;
- `PREDICTIONS-plane-clause.md` under the plane-model clause (e1bd536), which this build implements.

`console.txt` is the hold's output. Each `report_*.json` is one intent.

**Restore.** The calibration was copied aside, and its SHA-256 prefix was CC40538069E8B858 on the host and on the device. The restore path (stop the app, write a temporary file, move it into place) was tried on the unchanged bytes before the first write. The calibration was restored before the fixtures and again at the end. The device SHA matched CC40538069E8B858 each time, after a fresh start of the app, and after the display APK was reinstalled.

## Results against the predictions

Drag ends and lengths are those of the dry runs (35, 40 and 45 mm, 370/429/490 preview px), at a manual focus of 8.62 D.

| Step | Predicted under the earlier wording | Predicted under the clause | Observed | |
|---|---|---|---|---|
| S1: save, stored calibration (lens, stale image pose posC, a computer height at 8.50 D) | accepted, H ≈ 108.1 mm, spread ≈ 0.29 % | the same, plus `plane_from` "gravity" | accepted, saved, `plane_from` "gravity", H 108.119 mm, spread 0.299 %; the heights are 8.50 D (no plane_from) and 8.62 D (gravity, in_app); the pose is kept | as predicted |
| P1: photo at 8.62 D | **APPROX**, "pose stale" | **CALIBRATED**, gravity plane, `calibration_height` gs4s1 | **CALIBRATED**: `ruler_calibration`, `plane_from` "gravity", 33.746 µm/px, height 108.119 mm; `pose_moved_deg` 0.04° (from S1's `gravity_ref`); `pose_stale_reason` null; `calibration_height` {gs4s1, 8.62, gravity, spread 0.00299} | the clause's prediction; the earlier wording's fails, as intended |
| P1b: photo at 8.50 D (the computer height) | not in that file | APPROX, "pose stale: moved X.XX°", X > 0.5; `calibration_height.plane_from` null | APPROX, "approximate only: pose stale: moved 0.74°"; `calibration_height` {sgrest, 8.50, null, null} | as predicted: the stored pose is kept and still applies to its own height |
| reset, then the same lens again (no pose) | — | — | ok; lens f_px 3396.36 at 4032 px, k1, k2 as stored | |
| S2: save, phone alone | accepted, H ≈ 108.1 mm | the same, `plane_from` "gravity" | accepted, saved, `plane_from` "gravity", H 108.091 mm, spread 0.294 % | as predicted |
| P2a: photo at 8.62 D | CALIBRATED | CALIBRATED, `calibration_height` gs4s2 | CALIBRATED: 33.740 µm/px, height 108.091 mm, `pose_moved_deg` 0.01°, `calibration_height` {gs4s2, 8.62, gravity, 0.00294} | as predicted |
| P2b: photo at 8.20 D | APPROX | APPROX | APPROX, "approximate only: no calibration at 8.20 D" | as predicted |
| P2c: photo at 7.40 D | UNKNOWN | UNKNOWN | UNKNOWN, "focus 7.40 D is outside the calibrated 8.62–8.62 D" | as predicted |
| P2d: photo with autofocus | follows the reported focus: CALIBRATED within 0.02 D of 8.62, APPROX within 1.0 D, UNKNOWN beyond or unlocked | the same | autofocus reported 8.40 D: APPROX, "approximate only: no calibration at 8.40 D" (a locked state; unlocked would be UNKNOWN) | as predicted |

- **Repeatability across the saves:** 108.119 mm (S1) and 108.091 mm (S2), against 108.02–108.11 mm in the dry runs. The two saves differ by 0.03 %, so the reset and re-entering the lens changed nothing measurable. Their spreads, 0.299 % and 0.294 %, are below the 0.5 % bound on the gravity plane. That is the same 0.3 % tilt trend as in the dry runs.
- **Not run on the phone:** a tilt past 0.5° from a saved height's `gravity_ref`, and a spread over 0.5 %. The phone was not moved, and the spread comes from the ruler. Both are covered by `LogicTest.inAppHeightAppliesOnlyOnThePlaneModelItWasMeasuredOn` and the twin test.
- **Truth:** H is a plane distance and has no direct truth in view here. The tiers are the gate's subject; the length truth stays the card's ruler as in G-SCALE-1. These runs do not evaluate G-SCALE-1.

## Fixtures

Both were recaptured on the restored calibration, as in `PREDICTIONS-plane-clause.md`:

- `report_gs4fixphoto.json` becomes `python/tests/data/phone_report_photo.json`. It is a default photo; autofocus reported 8.48 D, so APPROX, "no calibration at 8.48 D", and `calibration_height` is null.
- `report_gs4cal.json` becomes `python/tests/data/phone_report_calibrate.json`. It is a length calibration, 45 mm at 8.62 D, with the 45 mm drag's ends in photo pixels.

Both carry `image.pose_stale_reason`, `image.calibration_height` and `camera.choice`. The twin tests now require those keys in both fixtures (`FRESH`), and the twin's key sets match them.
