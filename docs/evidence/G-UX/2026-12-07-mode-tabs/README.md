# Mode tabs at least 48 dp: two lines on narrow screens (issue #125, part 1)

Defect, measured: on the CI emulators (320 × 640 px at 160 dpi, so 320 dp wide), the mode tabs of the main screen are narrower than G-UX-1's 48 dp. `android/ci/touch_check.py` on PR #171's emulator dumps found:

| API | Controls | Tabs below 48 dp |
|---|---|---|
| 24 | 13 (uiautomator) | Live 32, Photo 32, Stitch 33, Measure 33 dp wide (52 high) |
| 29 | 13 (view hierarchy) | six at 37–38 dp |
| 34, 35 | 13 (view hierarchy) | all seven at 40 dp |

The issue's "45.7 dp on a 360 dp phone" follows from the same layout. The SM-N950F is 480 dp wide (480 dpi): its tabs are 62.7 dp, and the same check finds 0 of 12 controls too small there. That phone dump is the check's negative control: it does not flag a screen that meets the gate.

Fix:
- `ModeStrip.lines` gives one line when the strip's length allows every tab 48 dp after its 2 dp margins, else two lines (4 + 3). The length is the screen width less 12 dp in portrait, or its height less 16 dp in landscape.
- With two lines the dock gives the strip 108 dp instead of 56 (portrait) or 96 (landscape).
- `ModeStripLinesTest` checks the rule. Its first version kept one line and failed.
- The emulator test now runs `touch_check.py` (G-UX-1) on the main screen after the insets check. It was pushed alone first, to show it red on main's app.

The rest of #125 is not in this part:
- the mode-parameter summary pill;
- peaking colour, peaking sensitivity and the histogram;
- the Stitch map against the scale bar;
- the Super-res motion cue.

## Predictions (committed before the CI run of the fix and before the phone run)

| Check | Main (the check alone, then main's app) | Fix |
|---|---|---|
| CI emulators 24, 29, 34, 35 | `G-UX-1 FAIL`: the tabs above | pass: every control ≥ 48 dp, the tabs in two lines |
| CI emulator 21 | pass or not judged | pass or not judged |
| `ModeStripLinesTest` | its first version fails 2 of 3 | passes |
| SM-N950F (480 dp), Live, clickable controls | 12 controls, tabs 188 × 156 px | the same 12 controls with identical bounds (one line); `touch_check.py`: 0 too small |

The phone cannot show two lines: it is 480 dp wide. Its run is a regression check, with one screenshot. Landscape is not run on the phone; the rule's landscape length is covered by the test.

## Results

**CI, the check alone with main's app** (run 47729055961): `G-UX-1 FAIL` on API 24 (4 controls too small, uiautomator), 29 (6, view hierarchy), 34 (7) and 35 (7). API 21 passed. Prediction met. The fix's run: see the PR.

**Phone** (SM-N950F, API 33, locked, portrait, rotation 1/0 before and after, 35 s), in `run1-a-b2d4477-b-0abc75a/`:
- A and B have the same 12 clickable controls with identical bounds. The tabs are in one line, e.g. Live `[24,2318][212,2474]` and Super-res `[624,2318][813,2474]`.
- `touch_check.py` finds 0 too small in either.
- `screen_B.png` is the one screenshot.
- Prediction met.
