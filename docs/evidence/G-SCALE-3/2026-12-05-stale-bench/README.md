# G-SCALE-3: the stored pose goes stale on the moved bench

The phone stands where Foad left it at about 01:28 on 2026-12-05. The card turned about 90° in the frame, and the level reads 16.0–16.2°. The phone's stored calibration still holds the pose fitted on the earlier bench (lens from posC, height 107.525 mm at 8.50 D from sgrest, and the pose with its `gravity_ref`). Nothing was recalibrated: the calibration file read the same bytes (SHA-256 prefix CC40538069E8B858) before and after this run.

## Before the fix

`report_pstale1_before.json`: a photo at 8.50 D manual focus, with the build that was on the phone (no G-SCALE-3). Gravity had moved 0.72° from the pose's `gravity_ref`, yet the old pose was still applied: `plane_from` "image", `scale_source` "image_calibration", and 33.63 µm/px recorded as a measurement.

## With G-SCALE-3 (debug build of this branch)

| Photo | Focus | `pose_moved_deg` | `plane_from` | `pose_stale_reason` | `scale_source` | `um_per_px` | reason |
|---|---|---|---|---|---|---|---|
| `report_gs3a.json` | 8.50 D manual | 0.84 | gravity | pose stale: moved 0.84° | approx_thin_lens | null | approximate only: pose stale: moved 0.84° |
| `report_gs3b.json` | 8.50 D manual | 0.80 | gravity | pose stale: moved 0.80° | approx_thin_lens | null | approximate only: pose stale: moved 0.80° |
| `report_gs3def.json` | autofocus, 7.99 D | 0.85 | gravity | pose stale: moved 0.85° | approx_thin_lens | null | approximate only: no calibration at 7.99 D |

At the calibrated 8.50 D the stale pose takes the scale down from CALIBRATED to APPROX, with the reason. `live_stale_8.5D.jpg`, the live view at 8.50 D manual, shows the readout as "≈ 34.3 × 33.0 µm/px" and the bar as "≈ 20 mm". The Measure mode's refusal was not captured on the phone: entering it started a focus search that kept running in the dim scene. The engine refuses whenever the tier is not CALIBRATED, which the unit tests cover.

`pose_moved_deg` drifted from 0.72° to 0.80–0.85° over about 40 minutes with the phone at rest, while the battery cooled from 38.4 °C to 31.4 °C. That 0.1° change at rest is above the 0.07° in the gate's justification, and still well below 0.5°.

## Not a blind positive

The threshold was fixed after `report_pstale1_before.json` (0.72°) had been read. The STALE photos above therefore show that the code acts on the moved bench. They do not test the threshold blind.

## Negative control: the phone unmoved

`at-rest/`: 20 photos taken 10 s apart (02:13:04–02:16:15, manual focus 8.50 D, gravity from 500 ms windows of 50 samples), with nothing touched. They were taken with the build then installed (the display build); its gravity code is the one this PR leaves unchanged. Every reading in turn is taken as the reference, as a pose fitted at that moment would hold it (`python at-rest/rest_angles.py at-rest`):

- largest angle between two readings 0.144°, median 0.053°;
- **0 of 190 pairs beyond 0.5°: no false STALE from noise**;
- between consecutive readings, largest 0.141° (one step, between r09 and r10), median 0.019°.

Longer term: against the old pose, the reading went from 0.72° to 0.80–0.89° over about 45 minutes while the phone cooled, with no handling known to this run (other sessions may have used the phone between holds). That slow drift of about 0.15° is the largest change at rest seen so far, at 30 % of the threshold.

## Commands

```
adb -s <phone> install -r app-debug.apk
adb -s <phone> shell am start -n io.github.foadsf.holoscope/.MainActivity --es action photo --es run_id gs3a --ef focus_d 8.5
adb -s <phone> shell am start -n io.github.foadsf.holoscope/.MainActivity --es action photo --es run_id gs3def
adb -s <phone> shell am start -n io.github.foadsf.holoscope/.MainActivity --es action photo --es run_id gs3b --ef focus_d 8.5
adb -s <phone> exec-out screencap -p
```

`report_gs3def.json` also refreshes `python/tests/data/phone_report_photo.json` (the default-parameters photo with the new `pose_stale_reason` key). The calibrate fixture was not recaptured: a length calibration overwrites the phone's stored height, so it waits for the owner's go-ahead.
