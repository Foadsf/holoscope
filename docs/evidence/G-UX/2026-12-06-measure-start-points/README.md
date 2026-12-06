# Measure: the end points start off the centre column

In Measure the two end points started on the screen's centre column (buffer (0.4, 0.5) and (0.6, 0.5); at the phone's portrait rotation 90 that is x = 720, y = 955 and 1339). The usual focus gesture, a vertical drag from the middle of the preview, then starts on the end point: the 2026-12-06 diagnosis hold dragged (719, 1400) → (719, 1100), the length went 288 px → 64 px, the focus stayed at 0.03 D under autofocus, and the readout kept "no measurement: autofocus not locked".

Fix: the points start at buffer (0.35, 0.65) and (0.65, 0.65), off the image's middle in both directions, so in no orientation does a handle sit on the centre column. `MeasureStartTest` checks every orientation, two view sizes per shape and two buffer shapes: each point is more than half a handle plus 16 dp off the centre column, both handles lie whole inside the image, and they do not overlap. It fails on main (rot 90, 1440 x 2294 view: point at x 720).

## Predictions (committed before any phone reading)

Geometry from the diagnosis hold: portrait, rotation 90, image 1440 x 1920 view px from y = 187, 4/3 view px per buffer px.

| Step | Main (A) | Fix (B) |
|---|---|---|
| Measure tab, before any drag: end point centre | (720, 1339) | (504, 1435) |
| Measure tab, before any drag: length | 288 px | 432 px |
| Focus drag (719, 1400) → (719, 1100): length after | about 64 px (the end point moved) | 432 px (unchanged) |
| Focus drag: focus readout | unchanged from its autofocus value (0.03 D on this bench) | changes from its autofocus value |
| Focus drag: readout reason | "no measurement: autofocus not locked" | no longer "autofocus not locked" |
| End point dragged by (0, +250) from its centre | length grows by about 188 px | length grows by about 188 px |

A is the display build (main f5851bc; `git diff f5851bc 773765a -- android` is empty, so its app code is main's). B is this branch. The scale stays uncalibrated on this bench, so neither build shows a length in µm or mm.

## Phone A/B (2026-12-06, SM-N950F, portrait, rotation 1/0 before and after, battery 26.5–27.4 °C, 100 s)

Run in `run1-ab-7ceb713/`: A then B, each installed with `install -r`, force-stopped, started, Measure tapped after 7 s. Readings from UI dumps (`ui_*.txt`, `run_log.txt`); the B point drag also from the app's `measure a=… b=…` log line.

| Step | Main (A) | Fix (B) | Prediction |
|---|---|---|---|
| Measure tab: end point bounds | [636,1255][804,1423], centre (720, 1339) | [420,1351][588,1519], centre (504, 1435) | met both |
| Measure tab: length | 288 px | 432 px | met both |
| Focus drag (719, 1400) → (719, 1100): length | 66 px (end point moved to [636,959][804,1127]) | 432 px (end point did not move) | met both |
| Focus drag: focus readout | 0.27 D → 0.27 D | 0.59 D → 1.24 D | met both |
| Focus drag: reason | "autofocus not locked" → "autofocus not locked" | "autofocus not locked" → "focus 1.24 D is outside the calibrated 8.50–8.50 D" | met both |
| End point dragged by (0, +250) from its centre | 66 → 254 px (+188) | 432 → 617 px (+185) | met both |

The autofocus value at the start differs run to run on this dark bench (0.03 D in the diagnosis hold, 0.27 D and 0.59 D here); only the change matters. Two earlier attempts of this hold stopped after the A part on bugs in the hold script (29 s each, phone restored each time); the second read 288 → 64 px with the focus unchanged (∞, autofocus not yet settled), the same as above; the first one's readings were not kept. No files were created; rotation and the display build were restored after each.
