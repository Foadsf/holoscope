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
