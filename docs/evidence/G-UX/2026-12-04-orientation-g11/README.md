# G-UX-11 (pin, then system lock, then gravity), 2026-12-04, test phone on its stand

The gate is written in `docs/gates/UX.md` and was fixed before `run1`. Neither the gate text nor the capture order changed between the runs. Its world part was written after run2 and before its own first run.

## World part: the live preview was 90° off on the glass (fixed in run3)

The world part registers each screenshot, turned into the device's natural frame, to a gravity-recording photo of the bench. That photo is the scale work's `photo_posP.png`, taken at 15:36 and not committed. The card normal fitted from the photo's perspective is then carried onto the glass and compared with gravity in device coordinates. The refit from `scale/level` is in `fit_posP_rerun.json`: 1.64°, rms 2.89 → 0.27 px.

| Run | Build | Photo turn on the glass, every state | NCC | Normal vs gravity | Verdict | Control (+90°) |
|---|---|---|---|---|---|---|
| run2 | before the fix | 180° in all 9 states | 0.83 | 21.4° | FAIL | FAIL, 32.2° |
| run3 | `fix(preview)` | 90° in all 9 states | 0.988–0.989 | 1.64° | **PASS** | FAIL, 21.4° |

Each run has 9 states: pin 0/90/180/270 with the lock on and off, plus the system lock at `user_rotation` 3. The live gravity logged at each state is 3.5–3.6° from the photo's, so the stand has settled slightly since 15:36. The results are in `run2/world_x0.json`, `run2/world_x90.json` and the same names under `run3-preview-fix/`.

**Cause:** Camera2 sets the preview stream's buffer transform from `SENSOR_ORIENTATION`, and `SurfaceTexture.getTransformMatrix` carries it. On the phone the matrix logs as (0, −1, −1, 0): the 90° turn plus the usual texture y-flip. `PreviewRenderer` also turned the quad by the full `bufferRotation` (sensor minus display), so the sensor turn was applied twice. The picture therefore sat 90° clockwise off on the glass in every UI rotation, and in main's #3 build too.

**Fix:** the quad now turns only by `textureTurn`, which is what the matrix leaves: the display rotation. The letterbox aspect, tap and Measure geometry keep the raw-buffer rotation, so they now agree with what is drawn. Saved photos are not affected: they are stored as raw sensor-frame buffers with `sensor_orientation`, which is the frame the pose fit checks against gravity.

**Text:** the card text in `run3-preview-fix/pin0-lockon.jpg` reads left to right, not mirrored. Foad's top-down photo of the bench, turned 180° into the phone's frame, shows the same arrangement as that screenshot: steel ruler on the right, blade below the card, crosshair on the left, eraser above.

## run3 (fix build)

- Pin, system lock, gravity and persistence: PASS.
- No restart: FAIL, as in run2: 0 activity recreates and 1 camera reopen, from the bench's own intent.
- G-LIVE-1: PASS at 30.11 fps, p95 36.8 ms.
- Settings: the run started at accelerometer_rotation 1, user_rotation 0. The capture's restore left user_rotation at 3, because "free" alone does not put the old value back. The capture now restores user_rotation before freeing, and the phone was set back by hand.

## run2 (reported)

| Part | Verdict | Measured |
|---|---|---|
| Pin | PASS | All 8 states (0/90/180/270°, lock on and off) have window rotation equal to the pin, with the badge selected and the angle in the description. With the lock on, preview NCC against pin 0 is 0.9996 at 90°, 0.9990 at 180° and 0.9993 at 270°, and that quarter turn is the best match each time. The field of view is 149.4 mm in every state, the same as pin 0. |
| System lock | PASS | With the pin on Auto and the lock on, `user_rotation` 3 gives 270° and `user_rotation` 1 gives 90°. |
| Gravity | PASS | With the pin on Auto and the lock off, gravity is (0.69, 3.19, 9.25) m/s², at 12° with in-plane fraction 0.33. The window rotation is 0°. |
| Persistence | PASS | Pin 90°, force-stop, start: the first dump shows 90° and the badge. The field of view is 148.3 mm, 0.8 % from pin 0. |
| No restart | **FAIL** | 0 new `am_create_activity`, but 1 new camera `opened` line (16:12:21.475) after the first open. |
| G-LIVE-1 bench (pin Auto, lock on, `user_rotation` 3) | PASS | 30.13 fps against a 29.12 fps threshold. p95 interval 36.5 ms against 39.97 ms. 60.08 s, nothing blocked. |

**Cause of the no-restart failure:** `logcat_events_app.txt` shows `wm_new_intent` for `.MainActivity` at 16:12:19.607, then `wm_on_paused_called` and `wm_on_resume_called`. The camera reopens 1.9 s later. That intent is the bench's own `am start ... live_bench`. Delivering an intent to the running activity pauses and resumes it, and pause closes the camera; this behaviour predates this PR.

The event log shows no pause and no camera open for any pin, lock or gravity change. The gate counts every open from the first open through every state except the deliberate restart, and it is reported as FAIL as written. Making the bench start without a pause (for example `onNewIntent` without close/open) is a separate change in capture code that this PR does not own.

Settings were read before the run and restored after it: `accelerometer_rotation` 0, `user_rotation` 0 and `fixed_to_user_rotation` default, both before and after. The pin was left on Auto.

## run1 (superseded, kept as measured)

| Part | Verdict | Measured |
|---|---|---|
| Pin | FAIL | The pin-0 label was "0°". It is a single-line text node taller than it is wide, so the sideways-text check flagged it in both pin-0 states. The text is not drawn sideways; the label is simply narrow. |
| System lock | PASS | |
| Gravity | PASS | |
| Persistence | PASS | |
| No restart | FAIL | Counted from the ring buffer, which had evicted lines (the count was negative). |

**Fix before run2:** the label became "Pin %d°", and the no-restart count moved to streamed `adb logcat -T 1` files. The check was not changed.

## Files

`run2/` has:

- `*.xml` dumps;
- `*.jpg` screenshots at 40 %, with the SHA-256 of each full PNG in `screenshots_sha256.json`;
- `g11.json`: run log with the settings, the gravity lines and the scale-bar lines;
- `logcat_app.txt` (tag `holoscope*`);
- `logcat_events_app.txt` (event log lines naming the app);
- `result.json`: `python -m holoscope.gates.ux run2 --g11`;
- the bench files: `live_ux11-bench.csv`, `report_ux11-bench.json`, `gate_ux11-bench.json`.

`run1/` has the dumps, the two pin-0 screenshots and its judge output.
