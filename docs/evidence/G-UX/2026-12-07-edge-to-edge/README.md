# Edge to edge (issue #122)

With `targetSdk = 35`, Android 15 lays every window out under the system bars and the display cutout. The app had no inset handling, so on Android 15 the main screen's bottom controls (gallery, shutter, settings) would sit on the navigation bar.

Fix: `ui.SafeInsets.pad` pads the root of `MainActivity`, `GalleryActivity` and `SurfaceActivity` by the safe area. Per side, that is the larger of the visible system bars' inset and the cutout's safe inset; API 30+ gives it in one call, API 28–29 separately, API 21–27 has bars only. `SafeInsetsTest` (JVM) checks the combination.

CI check (`android/ci/emulator_test.sh`, every emulator API): after the actions, no clickable control of the main screen may intersect a visible navigation-bar frame (`InsetsSource`). It is not judged where the window dump has no such frame. It was pushed alone first (282d503, draft PR #166), with the stated intent of showing the API 35 failure on main.

## Predictions (committed before reading the CI run of the fix and before the phone run)

| Where | Main (the check alone, 282d503) | Fix |
|---|---|---|
| CI emulator API 35 | G-UX-INSETS fails: the bottom controls lie on the navigation bar | passes |
| CI emulator API 21, 24, 29, 34 | passes (judged or not judged) | passes |
| SM-N950F, API 33 (not edge to edge), main screen after launch | — | every clickable node's bounds equal main's (shutter [606,2534][834,2762], Live tab [24,2318][212,2474]); the navigation bar is still drawn below the app |

The phone cannot show the fix itself; Android 13 does not draw this app edge to edge. Its run is a regression check, with one screenshot. The gallery and the Surface result screen do not show over the lock screen, so on this locked bench they are not measured.

## Results

**CI**, emulator jobs of draft PR #166:

| Run | Code | API 35 | APIs 21, 24, 29, 34 |
|---|---|---|---|
| 47715566319 | the first check alone (282d503) | not judged: uiautomator wrote an empty dump (0 controls) | not judged (empty dumps on 21, 29 and 34; no bar frame on 24) |
| 47716450799 | main's app + the check with the view-hierarchy fallback (81dd991) | **FAIL**: `ShutterButton (122, 546, 198, 622)` on the navigation bar `(0, 616, 320, 640)` | not judged (no navigation-bar frame in the parsed format) |
| 47717157165 | the fix (04f6e23) | pass: 13 controls, 0 on the bar | not judged, pass |

- The prediction "API 35 fails on main" was first not measured: the uiautomator dump was empty, an instrument failure, and was never counted as a pass. The second check run measured it and found the failure.
- The prediction "API 35 passes with the fix" was met.
- APIs before 35 are not judged: the check finds no navigation-bar frame there in the format it parses. Those versions do not draw the app edge to edge.

**Phone** (SM-N950F, API 33, locked, portrait, rotation 1/0 before and after, 67 s), in `phone-a-b2d4477-b-04f6e23/`:
- A (main b2d4477, the new display build) and B (fix) have the same 12 clickable controls with identical bounds: shutter [606,2534][834,2762], Live tab [24,2318][212,2474], gallery [330,2564][498,2732]. Prediction met.
- The navigation bar frame is [0,2816][1440,2960], and the check finds 0 controls on it in both A and B. The view-hierarchy fallback gives the same 12 controls and the same shutter box as uiautomator.
- `screen_B.png` is the one screenshot: the navigation bar is drawn below the app, as before.
- The gallery and the Surface result screen are not measured on this locked bench.

At the end of the hold the display build b2d4477 was reinstalled. Its SHA-256 on the phone equals the local file (03c3b424…05c4f).
