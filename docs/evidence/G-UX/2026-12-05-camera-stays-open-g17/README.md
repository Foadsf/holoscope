# G-UX-17 (the camera stays open when an intent reaches the running app), 2026-12-05, test phone on its stand

The gate in `docs/gates/UX.md` was committed before run 1 (94d2240) and did not change. Capture: `android/ci/ux_audit.py <run> --g17`. Judge: `python -m holoscope.gates.ux <run> --g17 --out <run>/result.json`. Both builds ran in one phone session (`run1-console.txt`: installed APK SHA-256, battery 27.9 → 28.8 °C, `accelerometer_rotation` 1 and `user_rotation` 0 before and after). The display APK (main 55ae10c) was reinstalled at the end.

| Run (build, APK SHA-256 prefix) | Intents | Background | Screen off | Labels |
|---|---|---|---|---|
| run1-control-main-55ae10c (9472c049) | **FAIL**: 5 intents delivered, 5 camera reopens | PASS | PASS | PASS |
| run1-fix-43b0a93 (a0312371) | **PASS**: 5 intents delivered, 0 reopens, no activity recreate | PASS | PASS | PASS |

Details from `result.json`:
- **Intents.** Both runs saw five `wm_new_intent` lines for the app and no `am_create_activity`. All five reports (`probe` ×4, `live_bench` 10 s) were written with status "ok" in both runs. On main every intent reopened the camera: opens at 51.9 s (first), then 57.0, 01.3, 05.9, 10.3 and 14.9 s, one per send. On the fix the camera opened once.
- **Background.** Home, then `am start` 5 s later: in both runs no open while away, and one open after the return. The camera is closed on a real stop and opened again.
- **Screen off.** `KEYCODE_SLEEP`, then `KEYCODE_WAKEUP` 5 s later: in both runs no open while off, and one open after the wake-up.
- **Labels.** The `live` dump at the end passes G-UX-1, -3 and -7 in both runs.

What changed: the camera, the preview's GL thread and the sensors now run from `onStart` to `onStop` instead of `onResume` to `onPause`. An intent delivered to the running activity pauses and resumes it, but does not stop it. Two additions keep the old guarantees:
- A pause while the screen is off also closes them. Shown over the lock screen, an activity may be paused without being stopped on some devices. On this phone the screen going off stops the activity (`wm_on_stop_called` in both runs), so this branch was not exercised here.
- An intent asking for another lens (`--es camera <id>`) reopens on that lens, as the resume used to do. It was not exercised in this run.

Not judged here: the 10 s `live_bench` reports show about 17 fps drawn in both runs (168 on the fix, 159 on main) in a dark room at a 60 ms exposure. That is information only, not G-LIVE-1. G-UX-11's no-restart clause, which this fixes, will be judged again in G-UX-11's daylight rerun.

Folder contents: the app log (`logcat_app.txt`, tags `holoscope` and `holoscope.ui`) and the event log cut to the app's lines (`logcat_events.txt`). `marks.json` holds each step's line index in both logs (re-indexed to the cut event log). The folder also has `reports.json`, the `live` dump, a JPEG at 0.4 scale and the PNG's SHA-256. Intents, Background and Screen off re-judge from the folder. The labels contrast needs the original PNG, as in earlier G-UX evidence.
