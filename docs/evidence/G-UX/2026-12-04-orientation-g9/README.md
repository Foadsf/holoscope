# G-UX-9 (retired, FAIL) and G-UX-10, 2026-12-04, test phone on its stand

G-UX-9 was written before its first run and is reported as measured. It is retired with its text and thresholds unchanged; see `docs/gates/UX.md`. G-UX-10 is kept as a component check of the gravity rule only.

| Run | Build | G-UX-9-A | G-UX-9-B | G-UX-9-C | G-UX-10 | G-LIVE-1 bench |
|---|---|---|---|---|---|---|
| `run1-fullsensor` | manifest `fullSensor` | FAIL | FAIL | FAIL | FAIL | PASS, 30.11 fps, p95 36.3 ms |
| `run2-gravity` | app-side gravity follower | FAIL | FAIL | FAIL | PASS | PASS, 30.11 fps, p95 36.5 ms |

## Why G-UX-9 fails

- **A, no reference:** in both runs, with the lock on and with it off, `dumpsys window` shows `mProposedRotation=-1` (`orient.json`, `sensor_lines`). At the stand's tilt the platform's orientation sensor proposes nothing, so there is no rotation to compare against. The logged gravity is (0.67, 3.18, 9.25) m/s²: in-plane fraction 0.33, angle 12°.
- **B, forced rotation letterboxes:** `cmd window fixed-to-user-rotation enabled` makes the platform letterbox an app that requests its own orientation instead of turning it. See `rot-90` in `run2-gravity`: the window is 701 × 918 px and the scale bar is logged with `image_long_px=701`. The forced-rotation views are therefore not the app being turned.
- **C, one camera reopen:** each run logs one new camera `opened` line after the first and no new `am_create_activity`. These runs counted from the logcat ring buffer, which evicts lines within minutes, and they did not stream the event log, so the cause of the reopen is not separated here. In G-UX-11, with streamed logs, the same pattern was traced to the bench's `am start` (see `../2026-12-04-orientation-g11/README.md`).
- **D:** the bench passes in both runs.

G-UX-10 fails on `run1-fullsensor`: the platform proposes no rotation, so the window stays at whatever it had. It passes on `run2-gravity`: gravity says portrait (12° from upright, outside 25° of any other quarter turn) and the window is at 0°.

On the stand, gravity says portrait while Foad looks at the phone from its long side. No sensor can see that, which is why G-UX-11 adds the in-app pin and honours the system lock.

## Files

Each run folder has:

- `*.xml`: UI hierarchy dumps;
- `*.jpg`: screenshots at 40 %, with the SHA-256 of each full PNG in `screenshots_sha256.json`;
- `orient.json`: settings before and after, the sensor lines and the scale-bar lines;
- `result.json`: judge output from `python -m holoscope.gates.ux <dir> --orientation`;
- `live_ux9-bench.csv`, `report_ux9-bench.json` and `gate_ux9-bench.json`: the bench and its G-LIVE-1 verdict.

The system settings were read before each run and restored after it: `accelerometer_rotation` 0, `user_rotation` 0 and `fixed_to_user_rotation` default, both before and after.
