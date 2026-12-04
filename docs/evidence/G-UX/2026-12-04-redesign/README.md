# G-UX on the redesigned UI (2026-12-04)

Build f7653ad of `ux/redesign` (measured as 8ee153f before the rebase onto the merged #1 and #2; the app sources are identical) on the test phone (SM-N950F, Android 13, camera 0, 480 dpi). Gates: [docs/gates/UX.md](../../../gates/UX.md). All eight pass; the numbers are in [summary.json](summary.json).

| Gate | Result | Value | Threshold |
|---|---|---|---|
| G-UX-1 touch targets | PASS | smallest 48.0 dp of 231 targets in 21 states | ≥ 48 dp |
| G-UX-2 modes | PASS | all 7 modes 1 tap from Live, portrait and landscape | ≤ 2 taps |
| G-UX-3 text | PASS | tokens 12–16 sp (UiStyleTest); lowest on-screen contrast 9.5 : 1 over 287 text nodes | ≥ 12 sp, ≥ 4.5 : 1 |
| G-UX-4 orientations | PASS | no overlap or off-screen target; same controls in both | as written |
| G-UX-5 live rate | PASS | 30.07 fps / p95 36.7 ms (live), 30.11 fps / p95 36.4 ms (sheet open) | ≥ 29.12 fps, ≤ 39.97 ms |
| G-UX-6 thumb reach | PASS | shutter 76 dp; centre at 89.5 % height (portrait), 89.5 % width (landscape) | ≥ 64 dp, lower / outer 25 % |
| G-UX-7 labels | PASS | every target has a content description or text | all |
| G-UX-8 haptics | PASS | shutter 0.30 s, manual focus lock 0.23 s, search lock at the end of the search | one entry each |

Files: `<state>_<orientation>.xml` are the `uiautomator dump` hierarchies the judge read; the `.jpg` files are the screenshots at half size (the judge read the full-size PNGs, whose SHA-256 are in `screenshots_sha256.json`); `result.json` is the judge's output; `haptics.json` the app's `dumpsys vibrator_manager` entries around each action; `live/` the two G-LIVE runs with their CSVs, reports and verdicts. The status bar is hidden by the app's full-screen theme, so no screenshot shows it; the navigation bar is the system's.

Remarks:

- G-UX-4's upright check is by eye: in landscape the card's printed text reads upright; in portrait it is turned 90°, as in the pre-redesign build ([before](../2026-12-04-before-pr3-ui/)), because the card lies across the phone.
- G-UX-6 in landscape reads "away from the mode strip" as: the strip lies between the shutter and the screen centre, and the shutter is in the outer 25 % of the width (the judge's `shutter_reach`).
- G-UX-8: the focus-search lock vibrates when the search settles, 14.1 s after the tap for the 21-step search; the gate's 2 s applies to the shutter and to the manual focus lock, which vibrate on the tap.
- The scene changed between the before and after captures (other objects were placed next to the card); the UI does not depend on it.
- The phone's rotation setting was locked to portrait after the runs, matching what every earlier build forced.

Not covered: the Measure mode's handles and readout (hidden until the lead worker's `MeasureEngine` is wired, so no screenshot shows them); tap-to-focus on a region (the camera controller scores only the centre quarter; the screen says so); TalkBack read-through by a person.
