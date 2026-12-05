# G-SCALE-4 save and tiers: predictions, written before the run

Written on 2026-12-05 before the phone hold, from the G-SCALE-4 text and the code at 16897cb. The results are in `README.md` and are compared with these lines unchanged.

The owner allowed overwriting the phone's stored calibration for this test. The file is copied aside first (SHA-256 prefix CC40538069E8B858) and restored afterwards, with the restore checked byte for byte. The restore path (stop the app, write the file back, read it again) is tried on the unchanged bytes before the first write.

All drags are the dry runs' ends (35, 40 and 45 mm on the card's ruler); focus D = 8.62 D, manual.

## Setup 1: the calibration as stored

The calibration has the lens, the earlier bench's pose (posC) and a height at 8.50 D.

- **S1, in-app save at 8.62 D:** accepted, saved, with `gravity_ref`. The median is H ≈ 108.1 mm, within 0.1 % of the dry runs, and the spread is about 0.29 %. Afterwards the calibration has two heights, 8.50 D and 8.62 D (source in_app).
- **P1, photo at 8.62 D:** APPROX with "pose stale: moved X.XX°", X > 0.5. The stored pose is from the earlier bench and is stale before and after the save, and G-SCALE-3's pose check comes first.
  - So on this bench, an in-app save alone does not reach CALIBRATED while a stale pose is stored. G-SCALE-4's text does not say what an in-app calibration does with a stale pose. This is reported as a finding, not fixed in this run.

## Setup 2: the phone alone

The calibration is reset, and the same lens is entered again with no pose. This is the state of a phone calibrated in the app, with no computer.

- **S2, in-app save at 8.62 D:** accepted, saved, H ≈ 108.1 mm. The plane is gravity-normal in both setups, since setup 1's pose is stale.
- **P2a, photo at 8.62 D:** CALIBRATED, with `um_per_px` from S2's H. `pose_stale_reason` is null, and `pose_moved_deg` (from S2's `gravity_ref`) is below 0.5°.
- **P2b, photo at 8.20 D** (0.42 D from 8.62, within M = 1.0 D): APPROX.
- **P2c, photo at 7.40 D** (1.22 D from 8.62, beyond M): UNKNOWN.
- **P2d, photo with autofocus:** the tier follows the focus autofocus reports.
  - UNKNOWN if autofocus is not locked.
  - If it is locked: CALIBRATED within 0.02 D of 8.62, APPROX within 1.0 D, UNKNOWN beyond.
- **Not run:** the tilt past 0.5° from S2's `gravity_ref`. The phone is not moved, so this stays covered by `LogicTest.inAppHeightGoesStaleWithTiltAndGivesTheTiers` and the twin test.

## Fixture recapture, with the stored calibration restored

- **F, length calibration** (`calibrate --ef length_mm 45` with the 45 mm drag's ends in photo pixels, `--ef focus_d 8.62`): status ok. Its report keys equal the twin's `calibrate_len` keys, including `image.pose_stale_reason` and `camera.choice`. It replaces `python/tests/data/phone_report_calibrate.json`.

## Restore

After F, the app is stopped and the file is written back. The SHA-256 prefix must be CC40538069E8B858, after a fresh start of the app and after the display APK's reinstall.
