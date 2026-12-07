# Gallery viewer: the picture stays on the view (issue #128, part 1)

Claims, judged from the source at main a02b8fa (`GalleryActivity.ZoomImageView`):
- **No pan clamp:** a one-finger pan at zoom > 1 translates the matrix with no bound, so the picture can be dragged off the view.
- **Trapped off centre at 1×:** a pinch back is clamped only in scale (the zoom stops at 1×), not in position. At zoom ≤ 1 the pan is off, so a picture left off centre stays there.
- **A jump after a pinch:** the pan's last point is set only on `ACTION_DOWN`, by the first finger. When the first finger lifts after a pinch, the next move of the finger still down is measured from where the first finger came down.

Fix:
- **`ZoomPan.clamp`:** after every scale and pan step, the picture is centred on an axis where it fits the view, and leaves no gap at either edge where it is larger.
- **`ZoomPan.regrip`:** on `ACTION_POINTER_UP`, the pan goes on from the finger still down.
- **A log line** when a finger lifts: `gallery view event=up|pointer_up zoom=… image=l,t,r,b view=w,h`.
- **The test.** `ZoomPanTest`; its first commit kept today's behaviour and failed 3 of 3. In the fix commit, one input of its first case was corrected (the picture's vertical extent, 100–1600 → 50–1550), so that the case is the one its comment describes; the red run failed it for the same reason, no clamp.
- **The emulator check.** `android/ci/zoom_check.py`, run by `emulator_test.sh` on the API 35 image, pushes a test photo and opens it in the viewer. It drives four multitouch gestures with raw `sendevent`, reads the logged state, and deletes the photo afterwards:
  1. pinch out (the zoom must exceed 1.5, or the gestures did not register: not measured, which fails the job);
  2. pan right twice by 90 % of the width (no gap at the picture's left edge);
  3. pinch back to 1× around a point right of the centre (the picture ends centred within 1 px);
  4. pinch out, lift the first finger, move the other 5 px left (the picture moves −5 ± 2 px).

Phone: not measured, the phone is locked. The gallery cannot be opened on the locked bench, and show-when-locked is not changed.

## Predictions (committed with the instrument, before its CI run and before the fix)

CI's API 35 emulator (320 × 640 px), the zoom check:

| Check | Instrument commit (today's behaviour) | Fix commit |
|---|---|---|
| `ZoomPanTest` | 3 of 3 fail | pass |
| 1. pinch out | zoom > 1.5 (registers) | zoom > 1.5 |
| 2. pan right twice | FAIL: the picture's left edge > 0 (a gap) | pass: left edge ≤ 0, right edge ≥ view width |
| 3. pinch back to 1× | FAIL: the picture's centre more than 1 px from the view's | pass: centred within 1 px |
| 4. lift one finger, move 5 px | FAIL: the picture moves by about +130 px (the jump) | pass: −5 ± 2 px |
| emulator (35) job | fails with "G-UX-ZOOM FAIL" | passes |
| other emulator jobs (21, 24, 29, 34) | unchanged (the check runs on 35 only) | unchanged |

If the raw events do not register on the image, the check reports "not measured" and the job fails; that would be a failed instrument, not a result.

## Results on today's behaviour (CI, API 35 emulator, 320 × 640 px; the viewer is 320 × 616)

The first three runs failed in the instrument, not the app:
- **Run 47740477297:** the build job runs the unit tests, so the red `ZoomPanTest` skipped every emulator job. The next commit ignored that test for these runs only, and the fix commit removes the `@Ignore`.
- **Run 47740850756:** "not measured: no Gallery button". On these images uiautomator cannot dump the live camera screen; the existing `ui_main*.xml` are empty on API 29, 34 and 35. The check now finds the gallery button in `dumpsys activity top`, as `insets_check.py` does.
- **Run 47741918548:** "not measured: the pinch did not zoom". SELinux denied the shell user write access to `/dev/input/event2` (`avc: denied { write }`). The check now runs adbd as root on this google_apis image, and reports not measured without root.

Run 47742742568 measured today's viewer:

| Check | Result | Prediction |
|---|---|---|
| 1. pinch out | registered (zoom > 1.5) | met |
| 2. pan right twice | FAIL: image `[380.5, -180.8, 1091.6, 767.4]`, a 380 px gap at the left | met |
| 3. pinch back to 1× | FAIL: image `[303.2, 94.7, 623.2, 521.3]`, almost entirely off the 320 px view | met |
| 4. lift one finger, move 5 px | FAIL: the picture moved +129.4 px | met (about +130) |
| emulator (35) job | failed, "G-UX-ZOOM FAIL" | met |
| emulator 21, 24, 29, 34 | pass | met |

## Results with the fix (CI run 47743681608, API 35 emulator)

| Check | Today's behaviour (run 47742742568) | Fix | Prediction |
|---|---|---|---|
| 1. pinch out | registered | zoom 2.222, image `[-195.6, -172.8, 515.6, 775.4]` | met |
| 2. pan right twice | image left edge at 380.5 (a gap) | image `[0, -172.8, 711.1, 775.4]`: the left edge stops at 0 | met |
| 3. pinch back to 1× | image `[303.2, 94.7, 623.2, 521.3]` | zoom 1, image `[0, 94.7, 320, 521.3]`: centred on the 320 × 616 view | met |
| 4. lift one finger, move 5 px | +129.4 px | −5.0 px | met |
| emulator (35) job | failed | passed | met |
| emulator 21, 24, 29, 34; build; unit tests | pass | pass | met |

Phone: not measured, the phone is locked (the gallery cannot be opened on the locked bench).

## Summary

| Item | Verdict |
|---|---|
| A pan drags the picture off the view | measured on today's viewer (a 380 px gap); fixed (left edge stops at 0) |
| A pinch back to 1× leaves the picture off centre, with the pan disabled | measured (x 303–623 on a 320 px view); fixed (centred) |
| A jump after lifting one finger | measured (+129.4 px for a 5 px move); fixed (−5.0 px) |
