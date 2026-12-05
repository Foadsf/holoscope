# G-UX-19: Measure measures in pixels until the scale is calibrated

Phone: the test phone, on the bench Foad set up after moving it (2026-12-05), with the pin on Auto and `accelerometer_rotation` 1, `user_rotation` 0, read before and after each session. The app starts with autofocus as always. The calibration was not touched. Captured with `android/ci/ux_audit.py --g19` and judged with `python -m holoscope.gates.ux <run> --g19`.

Each run folder holds the dumps, `drag.json`, the judge's `result.json`, and 0.4-scale JPEGs of the screenshots. `screenshots_sha256.json` has the SHA-256 of each full PNG.

## Run 1 (gate as first committed: five parts)

| Build | APK SHA-256 | no_card | pixels | follows | reason | labels |
|---|---|---|---|---|---|---|
| Control: main a903209 (the display APK) | 86b817aa… | PASS | FAIL | FAIL | FAIL | PASS |
| Head d01efa2 | d64e96f3… | PASS | PASS | PASS | PASS | PASS |

- **Control.** The readout showed only "no measurement: focus 3.28 D is outside the calibrated 8.50–8.50 D", with no pixel count and no how-to. It failed Pixels, as the negative control must. Main a903209's Measure mode did not show a "not built" card.
- **Head.** The readout showed "288 px", the reason and "How to calibrate: set the focus by hand, then tap Calibrate scale."
  - After the drag, it showed 487 px. The handles moved from 384.0 to 649.3 view px apart, a ratio of 1.691; the pixel ratio was 1.691 (q = 1.000).
- **Not a pass for a person.** The head's screenshots (`run1-head-d01efa2/m1.jpg`, `m2.jpg`) show the exposure readout ("30.0 ms · ISO 250 · clip 1%") over the pixel count, and the level over the readout's right end. The dumps agree: the readout's bounds (157, 192)–(1282, 387) meet the exposure readout's (30, 192)–(582, 277). The control's readout has the same overlap; it was there before this change.
- No part checked this, so **G-UX-19 was amended** with "Clear of other text" (docs/gates/UX.md) before that part's first run. Judged on run 1's dumps, the new part fails in both builds, so it reaches the defect. The `result.json` files are the judge's output at run time, with five parts.
- **The fix** moves the readout down, below every top readout, the status line, the pin and the level that it would overlap on screen.

## Run 2 (gate with "Clear of other text": six parts)

| Build | APK SHA-256 | no_card | pixels | follows | reason | labels | clear |
|---|---|---|---|---|---|---|---|
| Head 68979ae | 0b947f4a… | PASS | PASS | PASS | PASS | PASS | PASS |

- The readout showed "288 px", then "489 px" after the drag. The handles moved from 384.0 to 651.5 view px apart, a ratio of 1.697; the pixel ratio was 1.698 (q = 1.001).
- In both dumps, no node with text meets the readout.
- **The level, by eye.** In `m1.jpg` and `m2.jpg`, the readout is below the level circle and below the exposure readout, and nothing covers its text.
- A first attempt at run 2 captured nothing: the run script joined the capture command to the next line, and `ux_audit.py` refused its arguments before any dump. The script was fixed and the run repeated.

Not covered: landscape and the pins, a calibrated scale (G-UX-14), and a person reading the screen.
