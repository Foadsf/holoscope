# After the bench move: predictions for G-SCALE-3 (blind) and a G-SCALE-4 dry run, written before any reading

Written on 2026-12-05, after the owner moved the phone on purpose, and committed before any reading on the new bench is looked at.

- **Training and held out:** every earlier bench is training data; this one is held out.
- **What is measured:** the build is main at eb84451, as merged; nothing is tuned after the post-move data. A miss is reported as a FAIL, with the numbers.
- **Nothing carries over from the old bench:** no drag ends, tick positions, segments, ROIs, crops, or focus settings picked from old photos. The stored calibration stays as it is, with the lens, the earlier bench's pose posC and the computer height at 8.50 D (SHA-256 prefix CC40538069E8B858). The pose and the height are what is under test.
- **Claims are limited to what was measured:** results on this bench and the earlier ones support nothing about the space between or beyond them.

**Disclosure.** At 10:06:47, a focus-check dry run of another branch took the phone lock. It wrote one `focus_search` report (no photo) at 10:06:58 before it was stopped. The owner's "phone placed" message came about then. That report has not been opened. It is kept aside unread until this file is committed, and it is not used for anything below.

## Hold 1: the blind test of G-SCALE-3

The restored calibration is used as it is. Nothing is adjusted by eye before the first photo.

1. `photo` with defaults (autofocus).
2. `photo --ef focus_d 8.50`, the stored height's setting.
3. `photo --ez focus_search true`: the focus-searched photo for the dry runs below. It is not analysed until the locator is committed (see below).

**Prediction.** `pose_moved_deg` (the angle between gravity now and posC's `gravity_ref`) is not known in advance.

- **If it is above 0.5°** (expected, since the phone was moved): the pose is STALE in both photos 1 and 2. They give `plane_from` "gravity" and `pose_stale_reason` "pose stale: moved X.XX°".
  - Photo 2 at 8.50 D is APPROX, with "approximate only: pose stale: moved X.XX°". The 8.50 D height has no `plane_from` and goes stale with the pose.
  - Photo 1's tier follows the focus autofocus reports: APPROX within 1.0 D of 8.50 D, UNKNOWN beyond. In either case, it has no `um_per_px`.
  - This is a PASS of G-SCALE-3's blind test.
- **If it is 0.5° or below:** the pose is applied (`plane_from` "image"), and photo 2 at 8.50 D is CALIBRATED on the old bench's pose and height. The phone was moved, so that is a move G-SCALE-3 did not detect. It is reported as a **FAIL**, with the reading, and the stated limit applies: a turn about the vertical leaves gravity in the camera frame unchanged, and is not detected.

## Hold 2: an in-app calibration as a dry run (G-SCALE-4)

Nothing is written to the calibration.

**The procedure for the drag ends, fixed before the photo is analysed:**

1. Photo 3's PNG goes through the automatic ruler locator in `python/holoscope/calib.py`, which hs-ux is writing. The locator must be committed before it is run on this photo. It is not run on, or tuned with, any post-move photo before that commit. It gives the ruler's line and tick pitch. Nothing is fitted by hand.
2. `docs/evidence/G-SCALE-4/2026-12-05-dry-runs/ticks_to_segments.py`, as committed, finds the 0.5 mm ticks along that line and fits its 1-D projective model.
3. **Interval rule:**
   - Ticks are indexed 0…N−1 along the line, left to right in the image.
   - A start tick s is valid when s + 90 ≤ N − 1.
   - Among the valid s, the one whose s + 80 tick (the 40 mm interval's end) is nearest the image centre is chosen. The drags run from tick s to ticks s + 70, s + 80 and s + 90 (35, 40 and 45 mm).
   - The ends are normalised over the frame, as Measure gives them.
4. The focus D is photo 3's focus-search peak, rounded to 0.01 D, at a manual focus.
5. Three `calibrate --es segments … --ez dry_run true` runs, as on 2026-12-05 (dry-runs folder), plus the wrong-length control (42 mm entered for the 40 mm interval).

**Prediction (G-SCALE-4 as written):**

- All three runs are accepted: (a) three drags at one manual focus, (b) each at least 300 preview px, (c) two or more lengths, (d) a spread of at most 1.0 %, (e) a median within 20 % of the thin-lens distance at D.
- `plane_from` is "gravity" if hold 1 found the pose stale, "image" otherwise.
- The three medians agree within 0.5 %.
- The wrong-length control is refused under (d).
- Whether the spread is also at most 0.5 % (the plane-model clause's bound for a saved gravity height) is reported, not predicted.
- The plane distance H itself is not predicted: no old-bench height carries over.

**Not run:**

- If the locator finds no ruler, or fewer than 91 ticks, or no valid s, the dry runs are not run, and that is reported as "not measured on this bench".
- A drag under 300 px is a refusal under (b), reported as measured.
- Nothing is saved: the owner's approval to save covered the #57 run, not this bench.
