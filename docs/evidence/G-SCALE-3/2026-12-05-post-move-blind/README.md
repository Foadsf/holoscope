# G-SCALE-3 after the bench move: the blind test (hold 1)

The owner moved the phone on purpose, and this bench is held out. The predictions (`PREDICTIONS.md`, a18a60b, 10:13:28) were committed and pushed before this hold. The run used main at eb84451 (the debug build), with the stored calibration as it was: lens, the earlier bench's pose posC, and the computer height at 8.50 D. Nothing was adjusted by eye.

**Hold:** 10:13:51–10:14:15, battery 26.2 °C, rotation 1/0 before and after. The display APK was reinstalled afterwards. The calibration's SHA-256 prefix was CC40538069E8B858 before and after; nothing was written.

| Run | Photo | `pose_moved_deg` | Plane | Tier | Predicted | |
|---|---|---|---|---|---|---|
| `report_pm1.json` | defaults (autofocus) | 17.43° | gravity, "pose stale: moved 17.43°" | UNKNOWN: autofocus reported 3.09 D, "focus 3.09 D is outside the calibrated 8.50–8.50 D" | STALE; tier by the reported focus: UNKNOWN beyond 1.0 D of 8.50 D | as predicted |
| `report_pm2.json` | manual 8.50 D, the stored height's setting | 17.54° | gravity, "pose stale: moved 17.54°" | APPROX, "approximate only: pose stale: moved 17.54°", no `um_per_px` | STALE; APPROX with that reason | as predicted |
| `report_pm3.json` | focus search, then the photo at its peak | 17.61° | gravity, "pose stale: moved 17.61°" | UNKNOWN: the peak was 6.27 D, outside 8.50 D ± 1.0 D | STALE | as predicted |

**Result: PASS of G-SCALE-3's blind test.** The move was detected in every photo, by a margin of 35× over the 0.5° threshold. The old bench's pose and height were not used as calibrated anywhere. The 8.50 D height went stale with its pose, and the other two photos were not at a calibrated setting.

- **The new bench, as measured:** device-frame gravity (0.14, 5.53, 8.43) m/s², against the old pose's `gravity_ref` (0.27, 0.04, 0.96) as a unit vector. The card's focus-search peak is 6.27 D, against about 8.6 D before, so the card is now farther from the lens. Autofocus with defaults settled at 3.09 D, not on the card.
- **A drift during the hold:** `pose_moved_deg` rose by 0.19° over the 24 s of the hold (17.43 → 17.54 → 17.61°). That is above the 0.07° seen at rest on the earlier bench. The phone may still have been settling after the move. It does not change the verdict.
- **Limit:** 17.5° is 35× the threshold. This blind test shows that a gross move is caught. It says nothing about the sensitivity near 0.5°, which stays as measured before: the non-blind 0.72° photo and the at-rest control (`docs/evidence/G-SCALE-3/2026-12-05-stale-bench/`).
- **Claim:** measured on this bench and the earlier ones only.
- **Photo 3** (`photo_pm3.png`) is kept for hold 2's dry runs. It is not analysed until the ruler locator is committed (see `PREDICTIONS.md`).
