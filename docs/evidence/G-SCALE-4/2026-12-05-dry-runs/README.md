# G-SCALE-4: dry runs of the in-app calibration on the phone

These are dry runs only: nothing was written to the phone's calibration. The calibration file read the same bytes (SHA-256 prefix CC40538069E8B858) before and after. The bench is the temporary one Foad left on 2026-12-05. Debug build of this branch; the phone's own calibration still holds the earlier bench's pose and height.

## Setup

1. `report_gs4p.json`: a photo with the app's focus search. The peak was at 8.62 D, and the card's mm ruler is sharp. `photo_gs4p_small.jpg` is a reduced copy of that photo.
2. On the host, `ticks_to_segments.py` takes the ruler line. Its baseline was fitted in that photo (y = −0.0793 x + 1416.2 px, rms 0.49 px over 13 columns); the band sits 7 px above it, with a pitch of about 15.2 px. The script finds 99 ticks at 0.5 mm, fits the 1-D projective model over all of them (rms 0.37 px), and gives the ends of 35, 40 and 45 mm intervals from the same start tick. They are normalised over the frame, as Measure gives drag ends:

```
python -I ticks_to_segments.py photo_gs4p.png 1560 1285.492 3075 1165.3525 15.2 2 35 40 45
```

3. The calibrate intent with those segments, manual focus 8.62 D, and `dry_run` true. Each run uses a fresh live preview frame (1440 × 1080).

## Results

| Run | Accepted | H per drag (mm) | spread | median H (mm) | thin lens (mm) |
|---|---|---|---|---|---|
| `report_gs4d1.json` | yes | 108.235, 108.083, 107.921 | 0.290 % | 108.083 | 111.58 |
| `report_gs4d2.json` | yes | 108.163, 108.018, 107.863 | 0.278 % | 108.018 | 111.53 |
| `report_gs4d3.json` | yes | 108.189, 108.042, 107.884 | 0.282 % | 108.042 | 111.55 |
| `report_gs4neg.json`: 42 mm entered for the 40 mm interval | **no**: "the drags disagree by 5.15 % (at most 1.0 %): check the lengths entered" | 108.273, 113.524, 107.952 | 5.15 % | — | 111.60 |

- **Segment lengths in the preview:** 370, 429 and 490 px, all above the 300 px floor (b).
- **Repeatability:** the three accepted medians lie within 0.065 mm of one another (0.06 %). The same drag ends were used each time, so this measures frame, focus and gravity noise. A person's placement is not measured.
- **Negative control:** refused under (d), as the gate requires.
- **Positive control:** the same drags with the right lengths are accepted.
- **Plausibility (e):** the median is 3.2 % under the thin-lens distance, well inside 20 %.

**A systematic trend inside each run.** H falls by about 0.29 % from the 35 mm drag to the 45 mm drag, the same in all three runs. So it is not noise. All three drags start at the same tick and run along the ruler, so a longer drag reaches farther across the card. The plane here is gravity-normal, because the stored pose is stale (G-SCALE-3), and the card's own tilt is not modelled. A plane-tilt error along the ruler would give exactly this trend. It is within (d)'s 1.0 %, but it means the accepted H depends on where the drags lie by a few tenths of a percent. This bounds what an in-app calibration on a gravity-normal plane can claim: about 0.3 % here.

## Not run on the phone

Saving an accepted calibration, and the tiers after it, change the phone's stored calibration. They wait for Foad's go-ahead (G-SCALE-4, "Saving on the phone"). They are covered by `LogicTest.inAppHeightGoesStaleWithTiltAndGivesTheTiers` and the twin's `test_in_app_calibration_from_drags`.

## Commands

```
adb -s <phone> shell am start -n io.github.foadsf.holoscope/.MainActivity --es action photo --es run_id gs4p --ez focus_search true
adb -s <phone> shell am start -n io.github.foadsf.holoscope/.MainActivity --es action calibrate --es run_id gs4d1 --ef focus_d 8.62 --es segments "'0.402204,0.423657,0.658466,0.396562,35;0.402204,0.423657,0.699405,0.392233,40;0.402204,0.423657,0.741571,0.387775,45'" --ez dry_run true
```

The segments value must be quoted for the phone's shell, which otherwise ends the command at the first `;`. The first attempt failed that way (each run got one drag and was refused under (a)), and was repeated with the quoting.
