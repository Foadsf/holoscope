# G-UX-11 (pin, then system lock, then gravity), 2026-12-04, test phone on its stand

The gate is written in `docs/gates/UX.md` and was fixed before `run1`. Neither the gate text nor the capture order changed between the runs.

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
