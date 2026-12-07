# The focus drag follows the viewer's up and down at every turn (issue #127, part 1)

Claim: when the labels turn (Pin 90° or 270°, G-UX-12), dragging up or down for the viewer does not move the focus, and the focus gauge is drawn sideways.

From the source, at main 7136449:
- The layout stays portrait and only the labels turn (G-UX-12). At a turn of 90° the viewer's up is the screen's +x, and at 270° it is the screen's −x.
- `GestureLayer` starts a focus drag only when the move from the gesture's start satisfies |dy| ≥ 3 |dx| on the screen, and scales the step by the screen's height. It was not told the turn: `MicroscopeScreen.setTurn` turns the scale bar, the level, the sheet and the labels, but not the gesture layer.
- So at 90° or 270° the drag the hint asks for ("Drag up or down to focus") is refused, and a sideways drag for the viewer moves the focus instead.
- The gauge is drawn along the screen's right edge with portrait text, so at 90° and 270° it reads sideways.

Fix:
- **`FocusDrag`** maps a drag into the viewer's frame, with the same right and down vectors as `MicroscopeScreen.viewerPoint`. The drag starts when |vy| ≥ 3 |vx| for the viewer, and a drag over the viewer's full height sweeps half the focus range, as in portrait.
- **`GestureLayer`** implements `Turnable`, and `MicroscopeScreen.setTurn` passes it the turn.
- **The gauge** is drawn in the viewer's frame, at the viewer's right edge of the image, so its text reads upright.
- **The test.** `FocusDragTest`: its first commit kept today's rule and failed 3 of 4. Portrait, the fourth, passed, as it should.

## Predictions (committed before the CI run of the fix and before the phone run)

Phone: SM-N950F, Live, Pin 90°. Each build first gets a known manual focus from one "+ 0.01 D" nudge in the sheet; the sheet is then closed. A = main 7136449, B = this fix.

| Check | A (main) | B (fix) |
|---|---|---|
| CI, first commit (the test alone) | `FocusDragTest`: 3 of 4 fail | — |
| CI, all jobs | — | pass |
| A 600 px drag along the screen's +x (the viewer's up), top readout before and after | unchanged (0.00 D) | rises by 2.0 ± 0.2 D (600 / (2 × 1440) of the 10 D range) |
| A 300 px finger-up drag along the screen (the viewer's sideways), readout before and after | rises by 0.4 to 0.8 D | unchanged (0.00 D) |
| Screenshot mid-drag, along the axis the build accepts | gauge vertical at the screen's right edge, text sideways for the viewer | gauge along the image's edge on the viewer's right, text upright for the viewer |
| Crashes | none | none |

The hold script was dry-run first with adb stubbed: a full pass, and a pass with the time guard firing at 15 s. Both restored the pin, the display build and rotation, and removed the lock. The hold stops itself at 7 min, so the restore ends inside 9 min.

## Results, run 1 (SM-N950F, API 33, locked, Pin 90°; hold 155 s, battery 24.5–26.2 °C), in `run1-a-7136449-b-0576fa7/`

The script was the one dry-run above, unchanged.

| Check | A (main 7136449) | B (fix 0576fa7) | Prediction |
|---|---|---|---|
| 600 px drag along the screen's +x (the viewer's up) | 0.04 → 0.04 D (+0.00) | 0.04 → 2.10 D (+2.06) | met (A unchanged; B 2.0 ± 0.2 D) |
| 300 px finger-up drag along the screen (the viewer's sideways) | 0.04 → 0.69 D (+0.65) | 2.10 → 2.10 D (+0.00) | met (A 0.4 to 0.8 D; B unchanged) |
| Screenshot mid-drag (gauge) | not measured | not measured | — |
| Crashes | none | none | met |

- **Screenshots, not measured:** both mid-drag captures hold only the top 640 rows. Every pixel below is fully transparent (alpha 0), so the gauge is not in either picture. The cause is not known; the capture ran 1.3 s into a 3 s injected swipe. The pictures are kept as they came.
- **Restore:** the pin went back to Auto as found, no new files, display build reinstalled with a matching SHA, rotation 1/0, lock removed.

## Summary

| Item | Verdict |
|---|---|
| At Pin 90°, the drag the hint asks for (the viewer's up) | main: refused (+0.00 D); fix: moves the focus (+2.06 D) |
| At Pin 90°, a sideways drag for the viewer | main: moves the focus (+0.65 D); fix: refused (+0.00 D) |
| The gauge upright at Pin 90° | from the source and `FocusDragTest` only; not measured on the phone |
