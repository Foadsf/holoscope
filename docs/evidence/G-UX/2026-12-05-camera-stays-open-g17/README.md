# G-UX-17 (the camera stays open when an intent reaches the running app), 2026-12-05, test phone on its stand

The gate in `docs/gates/UX.md` was committed before run 1 (94d2240) and did not change. Capture: `android/ci/ux_audit.py <run> --g17`. Judge: `python -m holoscope.gates.ux <run> --g17 --out <run>/result.json`. Both builds ran in one phone session (`run1-console.txt`: installed APK SHA-256, battery 27.9 → 28.8 °C, `accelerometer_rotation` 1 and `user_rotation` 0 before and after). The display APK (main 55ae10c) was reinstalled at the end.

| Run (build, APK SHA-256 prefix) | Intents | Background | Screen off | Labels | Camera taken while paused |
|---|---|---|---|---|---|
| run1-control-main-55ae10c (9472c049) | **FAIL**: 5 intents delivered, 5 camera reopens | PASS | PASS | PASS | not run (added after run 1) |
| run1-fix-43b0a93 (a0312371) | **PASS**: 5 intents delivered, 0 reopens, no activity recreate | PASS | PASS | PASS | not run (added after run 1) |
| run2-fix-1d05d65 (d19b66eb), rebased on main e3979c1, adds the resume check | **PASS**: 5 delivered, 0 reopens | PASS | PASS | PASS | **PASS** |

| Run 3 (build, APK SHA-256 prefix) | Intents | Background | Screen off | Labels | Camera taken while paused | Camera refused |
|---|---|---|---|---|---|---|
| run3-control-e0ab521 (84d7bc9f) | PASS | PASS | PASS | PASS | **FAIL**: no `opened` line after the return (see below) | **FAIL**: after the refusal ended, the bench drew 0 frames |
| run3-fix-ff21173 (7d97fa41; built at f0b6391, which adds only capture and judge) | PASS: 0 reopens | PASS | PASS | PASS | PASS | **PASS** |

Run 3 followed the API 21 emulator failure of e0ab521 (run 47488727319): live_bench wrote no report after the camera service died. The "camera refused" part was added after run 2, before its first run (f6d6cf2). It uses `cmd media.camera set-uid-state <app> idle`, which makes the camera service refuse the app, then `reset-uid-state`. Run 3 ran in one phone session (`run3-console.txt`: battery 29.9 → 31.2 °C, settings 1/0 before and after, display APK reinstalled).

**Camera refused, run 3** (`refused.json`, `result.json`):
- Fix: photo, focus_search and live_bench sent while refused each reported "failed" within 1.4 s. Each report gives the camera service's reason (`CAMERA_DISABLED … cannot open camera from background`). After the reset, the bench reported "ok" with 153 drawn frames. No `am_crash` or `am_anr`.
- Control e0ab521: every action also wrote a report, so the API 21 no-report case was not reproduced here. Photo failed with "camera not ready", focus_search with "no analysis stream", and live_bench ended "ok". After the reset, the bench reported "ok" with 0 drawn frames: nothing opened the camera again, and the preview stayed dead.

**The control's "taken while paused" failure, run 3:** the camera app evicted the app (`EVICT` at 07:45:12), and the app stopped at 07:45:12.672 and started again at 07:45:22.932. The bench after the return reported "ok" with 153 frames, which needs a ready camera, yet no `opened` line was logged until the next part (07:46:09). The cause is not separated here. The same build passed this part in run 2, and the fix logged its reopen in both runs.

The "camera taken while paused" part was added to the gate after run 1 and before its first run (71160e9); the other parts did not change. Run 2 ran in its own phone session (`run2-console.txt`: battery 27.6 → 28.0 °C, settings 1/0 before and after, display APK reinstalled).

**Camera taken while paused, run 2** (`camera_events.json`, `report_cam.json`, `result.json`):
- The phone's camera app (`org.lineageos.aperture/.CameraActivity`) was started over the running app. The camera service logged `EVICT device 0 client held by package io.github.foadsf.holoscope` at 02:54:04, then the camera app's `CONNECT` and the app's `DISCONNECT` at 02:54:05. The camera was taken from the app, not closed by it first.
- The event log has the app paused at 02:54:03.056 and stopped at 02:54:04.360. The camera service stamps whole seconds, so whether the eviction came just before or just after `onStop` cannot be separated.
- After the return the app logged a camera `opened` line, and the 5 s bench report has status "ok" with 85 drawn frames. There was no `am_crash` or `am_anr` for the app.
- The committed `camera_events.json` is cut to the lines stamped after the run's start (6 of 87). The rest of the camera service's log is other apps' use from before the run.

**Not exercised on the phone:**
- An app that stays visible while it is paused, as in split screen, losing the camera. Run 2 added a check for this case: at resume, if the camera has delivered no result for 1 s, it is opened again. In run 2 the return went through `onStart`, not through that check. On this phone (Android 13), split screen cannot be entered from the shell without changing a system setting. Run 2's Intents part shows that the check does not fire falsely after an intent (0 reopens).
- The screen going off while the app is only paused (this phone stops the app).
- An intent asking for another lens.
- The 30 s and 60 s timeouts firing.
  - In run 3 the refused opens failed at once, so every report came from the camera error path.
  - The timeouts' decisions have unit tests (`ActionTimeoutsTest`), but their timers did not run on the phone.
  - On the API 21 emulator, ff21173's job (145581168946) hit the camera service crash again. Every action wrote a report naming the unavailable service, and the job passed in the tolerated way (exit 4 on ca21).

Run 1 details, from `result.json`:
- **Intents.** Both runs saw five `wm_new_intent` lines for the app and no `am_create_activity`. All five reports (`probe` ×4, `live_bench` 10 s) were written with status "ok" in both runs. On main every intent reopened the camera: opens at 51.9 s (first), then 57.0, 01.3, 05.9, 10.3 and 14.9 s, one per send. On the fix the camera opened once.
- **Background.** Home, then `am start` 5 s later: in both runs no open while away, and one open after the return. The camera is closed on a real stop and opened again.
- **Screen off.** `KEYCODE_SLEEP`, then `KEYCODE_WAKEUP` 5 s later: in both runs no open while off, and one open after the wake-up.
- **Labels.** The `live` dump at the end passes G-UX-1, -3 and -7 in both runs.

What changed: the camera, the preview's GL thread and the sensors now run from `onStart` to `onStop` instead of `onResume` to `onPause`. An intent delivered to the running activity pauses and resumes it, but does not stop it. These additions keep the old guarantees (the third from run 2, the fourth from run 3):
- A pause while the screen is off also closes them. Shown over the lock screen, an activity may be paused without being stopped on some devices. On this phone the screen going off stops the activity (`wm_on_stop_called` in both runs), so this branch was not exercised here.
- An intent asking for another lens (`--es camera <id>`) reopens on that lens, as the resume used to do. It was not exercised in this run.
- At resume, a camera that has delivered no result for 1 s is opened again. Another app can take the camera while this one is paused, and `CameraController` does not report a disconnect. The check is skipped while an action runs, since a still or burst capture can hold the preview's results back on purpose. From run 3 the clock starts at the open; in run 2 it started at the first result, so a camera just opened counted as lost.
- Every intent's action ends with a report when the camera never answers (`ActionTimeouts`, with unit tests).
  - An intent arriving while the camera is unavailable starts a fresh open.
  - The camera error clears the ready flag.
  - An action waiting for the camera fails after 30 s, and a running photo or focus search after 60 s, with the camera's last error in the warning.
  - Late callbacks of an ended run are ignored.

Not judged here: the 10 s `live_bench` reports show about 17 fps drawn in both runs (168 on the fix, 159 on main) in a dark room at a 60 ms exposure. That is information only, not G-LIVE-1. G-UX-11's no-restart clause, which this fixes, will be judged again in G-UX-11's daylight rerun.

Folder contents: the app log (`logcat_app.txt`, tags `holoscope` and `holoscope.ui`) and the event log cut to the app's lines (`logcat_events.txt`). `marks.json` holds each step's line index in both logs (re-indexed to the cut event log). The folder also has `reports.json`, the `live` dump, a JPEG at 0.4 scale and the PNG's SHA-256. Run 2 adds `camera_events.json` and `report_cam.json`. Intents, Background, Screen off and Camera taken while paused re-judge from the folder. The labels contrast needs the original PNG, as in earlier G-UX evidence.
