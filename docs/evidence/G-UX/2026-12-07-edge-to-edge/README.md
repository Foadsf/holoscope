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
