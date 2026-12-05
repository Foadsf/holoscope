# G-UX-18 (calibrating the scale from Measure mode), 2026-12-05, test phone on its stand

The gate in `docs/gates/UX.md` was committed before run 1 (cbc7e82) and did not change. Capture: `android/ci/ux_audit.py <run> --g18`. Judge: `python -m holoscope.gates.ux <run> --g18 --out <run>/result.json`. Both builds ran in one phone session (`run1-console.txt`: installed APK SHA-256, battery 27.0 → 34.7 °C, `accelerometer_rotation` 1 and `user_rotation` 0 before and after). The display APK, now main 44e0aae, was reinstalled at the end.

**Dry runs only.** Every check through the panel and the intent reference used `dry_run`; "Save" was never tapped. The stored calibration (`shared_prefs/calibration.xml`, 634 B) had SHA-256 cc40538069e8b858… before and after both runs. That prefix is also the one the scale lead recorded for its G-SCALE-4 dry runs.

Segments and focus: the scale lead's accepted G-SCALE-4 dry runs (#55, `docs/evidence/G-SCALE-4/2026-12-05-dry-runs/`). Start (0.402204, 0.423657), ends at the 35, 40 and 45 mm marks, manual focus 8.62 D. The capture first sent those segments by intent as a reference dry run. It then moved the Measure end points onto them by swipes, using the buffer-to-screen mapping the overlay logs when the panel opens (`measure geo …`). The positions the app held were logged after each drag (`measure a=… b=…` in `logcat_app.txt`).

| Run (build, APK SHA-256 prefix) | Entry | Accepted check | Refused check | Size hint | Nothing saved | Scale card | Labels |
|---|---|---|---|---|---|---|---|
| run1-control-13d10a1, #55's head (00a9b55b) | **FAIL**: no "Calibrate scale" control | FAIL | FAIL | FAIL | PASS | FAIL | FAIL |
| run1-fix-9324985 (06e0ae66) | PASS | PASS | PASS | PASS | PASS | PASS | PASS |

The fix, from `result.json` and `g18.json`:
- **Entry.** "Calibrate scale" is in Measure mode and not in Live mode. The panel has the length control ("Length 10 mm", with ±1 and ±5 mm), "Add drag", "Check", "Save" and "Cancel". The panel went to the bottom of the image area (y 1583–2185 px), and both handles stayed clear of it.
- **Accepted check.** The three drags were 370, 430 and 491 px, and the panel read "Check passed: plane distance 107.91 mm at 8.62 D; the drags agree within 0.41 %". The report has `in_app` accepted, dry_run true, saved false, drags 3, and height_mm 107.912.
  - The intent reference at the same ends gave 108.065 mm with a 0.29 % spread, matching the lead's 108.02–108.08 mm. The 0.14 % between them is the handles' placement by swipe, within about a pixel.
- **Refused check.** With 42 mm entered for the 40 mm mark, the panel read "Not calibrated: the drags disagree by 5.15 % (at most 1.0 %): check the lengths entered". That is exactly the report's `in_app.reason`.
- **Size hint.** At 185 px "Add drag" was disabled; at 370 px it was enabled. The threshold is the calibration's own `InAppCalibration.MIN_SEGMENT_PX`, read through the app, not a copy.
- **Scale card.** The how-to text now says to use Measure mode and "Calibrate scale". It no longer says that calibration runs from a computer.
- **Labels.** G-UX-1, -3 and -7 pass in all five panel dumps (open, short drag, long drag, accepted, refused).

Not covered here:
- Saving, which waits for Foad's go-ahead; it is the lead's `inAppCalibrate(…, dryRun=false)`.
- The panel at pins 90/180/270 (it does not turn with the labels yet).
- A person placing the points by hand.

The folders keep JPEGs at 0.4 scale and the PNGs' SHA-256, as in earlier G-UX evidence. The labels contrast needs the original PNGs to re-judge.
