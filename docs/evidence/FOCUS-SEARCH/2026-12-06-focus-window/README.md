# Focus search on a chosen window (issue #113 part 1, G-SCALE-2 prerequisite 1)

Before: `CameraController.setFocusRegion` existed with no caller. The focus search always scored the centre box (buffer (0.5, 0.5), a quarter of the frame wide). A tap in manual focus searched the centre and showed "Focus search scores the centre box". `focus_search` intents had no window.

After:
- `focus_search` takes `--ef roi_x --ef roi_y --ef roi_size`, normalised to the analysis buffer (sensor orientation). The window is clamped to lie inside the frame, with the size kept in [0.05, 1]. Without these extras an intent run goes back to the centre box.
- Every focus_search report carries the window in use as `params.roi_x`, `roi_y` and `roi_size`.
- A tap in manual focus searches on a box of the default size at the tapped point. The window holds for later searches until the next tap.
- The twin (`twin_app.py`) takes the same extras, reports the same params and scores the same box. Its default box was the central half; it is now the app's centre box, a quarter of the frame wide.

Tests: `FocusWindowTest` (JVM) and `test_twin_focus_window.py` hold the same clamp and pixel-box table. The Python test also checks the twin's score against core `focus_score` (edge pixels replicated), and runs the twin end to end with sim3d.

## Predictions (committed before any phone reading)

Phone: SM-N950F, portrait, rotation 90. The preview image is 1440 x 1920 view px from y = 187, as measured in the Measure A/B of the same day. A is main (ef871c0, the display build); B is this branch.

| Step | Main (A) | Fix (B) |
|---|---|---|
| Live tab, focus drag (719, 1400) → (719, 1100), then a tap at (300, 700) | a focus_search report with `source` user; its params have no `roi_x` | a focus_search report with `source` user; `roi_x` 0.267 ± 0.01, `roi_y` 0.792 ± 0.01, `roi_size` 0.25 |
| Intent `focus_search` with `roi_x` 0.0, `roi_y` 0.3, `roi_size` 0.2 | not run | params `roi_x` 0.1, `roi_y` 0.3, `roi_size` 0.2 (clamped), whatever the status |
| Intent `focus_search` with no window | not run | params `roi_x` 0.5, `roi_y` 0.5, `roi_size` 0.25 |

The tap point in the buffer: u = 300 / 1440 = 0.208, v = (700 − 187) / 1920 = 0.267, and at rotation 90 the buffer point is (v, 1 − u) = (0.267, 0.792).

This dark bench may give no focus peak; the run then fails with the app's warning. That is not part of this check. The windows' score curves are recorded, but no claim is made about them.

Not measured on the phone: `CONTROL_AF_REGIONS` under autofocus. A tap under autofocus still does nothing, as before.

## Phone run (2026-12-06, SM-N950F, portrait, rotation 1/0 before and after, battery 24.4–26.6 °C, 161 s)

Run in `run1-ab-404ca6d/` (reports and `run_log.txt`). A and B were each installed with `install -r`, force-stopped and started. Then the Live tab, the focus drag and the tap.

| Step | Main (A) | Fix (B) | Prediction |
|---|---|---|---|
| Tap at (300, 700) after a focus drag | focus_search, source user, no `roi_*` params | focus_search, source user, `roi_x` 0.2671875, `roi_y` 0.7916667, `roi_size` 0.25 | met |
| Intent `roi_x` 0.0, `roi_y` 0.3, `roi_size` 0.2 | not run | `roi_x` 0.1, `roi_y` 0.3, `roi_size` 0.2 | met |
| Intent with no window | not run | `roi_x` 0.5, `roi_y` 0.5, `roi_size` 0.25 | met |

Statuses, for the record only (no prediction was made about them). Both taps and the centre-box intent failed with "no focus peak between lo and hi". The corner window at (0.1, 0.3) found a peak at 6.20 D, status ok. On this dark bench the texture is off-centre.

At the end of the hold the display build (main ef871c0) was reinstalled. Its SHA-256 read on the phone (`sha256sum` of the installed base.apk) equals the local file: 304534831ea4e47286a7b2116e9fe797663f374470ba8e11828b11a67f81fa79. The 4 files the run created were deleted.
