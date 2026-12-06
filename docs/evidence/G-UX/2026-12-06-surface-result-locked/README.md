# Surface result on a locked phone

## Cause (diagnosis hold 2026-12-06 23:52, display build ef871c0)

The phone has a secure lock screen. `MainActivity` shows over it; the gallery and the Surface result screen (`SurfaceActivity`) do not, on purpose, because a capture must not show over the lock screen. After a Surface shot the app opened `SurfaceActivity` regardless, with these effects:
- The app's task became [SurfaceActivity, MainActivity], both STOPPED, with `isSleeping=true`; the window focus was the lock screen's `NotificationShade`.
- `MainActivity` closed the camera.
- A `photo` intent sent then was reported as "delivered to the top-most instance", but `onNewIntent` runs only on resume, and `MainActivity` never resumed. No report came within 60 s, not even the failed report that the 30 s camera wait writes, so that wait never armed.
- For a user on a locked phone, the app dropped behind the lock screen after a Surface shot.

The 2026-12-06 tap-through ran Stitch right after Surface. It recorded an empty screen and no new files, and the verdict was "no report in 75 s (by design)". That fits this bug.

## Fix

After a Surface shot, the app opens the result screen only when the phone is unlocked (`SurfaceMode.opensResult`, using `KeyguardManager.isKeyguardLocked`). On a locked phone it stays on the main screen. The status line gives the run's own message followed by "Surface saved. Unlock the phone to open it from the gallery." The result screen still does not show over the lock screen. On an unlocked phone nothing changes; that case cannot be tested on this bench, which stays locked. `SurfaceResultTest` (JVM) checks the rule; it does not compile on main.

## Predictions (committed before any phone reading)

A is main (08dcc25), B is this branch. The phone stays locked. Each Surface shot is taken by hand: Surface tab, focus drag, shutter.

| Step | A (main) | B (fix) |
|---|---|---|
| after the Surface report: window focus | not `MainActivity` (the lock screen) | `MainActivity` |
| after the Surface report: a `SurfaceActivity` record in the app's task | yes | no |
| after the Surface report: status line | — | contains "Unlock the phone to open it from the gallery." |
| `photo` intent (`focus_d` 8.5) sent then | no report within 45 s | a report, status ok, within 45 s |
| Stitch right after a Surface shot: Stitch tab, focus drag, shutter | no app status text on screen; focus stays on the lock screen | focus `MainActivity`; within 20 s a status line beginning "Stitch:" |

B runs twice from a fresh start: Surface then Stitch, and Surface then the photo intent. A runs once: Surface, the photo intent, then the Stitch taps.

## Phone runs (2026-12-07, SM-N950F, locked (`isKeyguardShowing=true`), portrait, rotation 1/0 before and after each)

`diag-main-ef871c0/` holds the diagnosis hold (182 s): the activity dump trimmed to the app's lines, the app log and the run log. `run1-ab-a5eaa96/` is the A/B (456 s, battery 25.5–29.4 °C). `run2-status-a5eaa96/` (117 s, 29.5–30.1 °C) repeats B's Surface shot, reading the screen at once.

| Step | A (main) | B (fix) | Prediction |
|---|---|---|---|
| after the Surface report: window focus | `NotificationShade` (the lock screen) | `MainActivity` (B1, B2, B3) | met |
| after the Surface report: a `SurfaceActivity` record | yes | no (B1, B2, B3) | met |
| status line right after the report | — | "surface: 4% of cells with a depth Surface saved. Unlock the phone to open it from the gallery." (B3) | met (in run 2) |
| `photo` intent (`focus_d` 8.5) sent then | no report within 45 s, focus still on the lock screen | report status ok after 3 s (B2) | met |
| Stitch right after a Surface shot | no app text on screen, focus on the lock screen, no new files | focus `MainActivity`; "Stitch: tile 1 of 9 taken; bring the yellow frame onto the picture" within 14 s (B1) | met |

In run 1 the status check came 4–7 s after the report, and the status line had already gone: every status hides after 4 s (`MicroscopeScreen.setStatus`). So run 1 recorded only the tab labels, and run 2 read the screen at once.

Stitch: the 2026-12-06 tap-through's "no report in 75 s (by design)" was this bug, not the design. After the Surface shot the app was behind the lock screen, and the Stitch taps never reached it. With the fix, the same taps start a Stitch run. Its 9 tiles and the final report were not waited for here.
