# G-UX-15 (the settings sheet, the scale bar and the level turn with the labels), 2026-12-04, test phone on its stand

The gate in `docs/gates/UX.md` was committed before run 1; it was 87448f6 after the rebase, b5cde9f before it. Its text and thresholds did not change. The room was dark, so the capture lit the bench with the app's torch. Capture: `android/ci/ux_audit.py <run> --g15`. Judge: `python -m holoscope.gates.ux <run> --g15`, with `--extra-turn 90` for the control. Results: `result_x0.json` and `result_x90.json` in each run folder.

| Run (build) | Scale bar | Level | Sheet | Control: turn +90° |
|---|---|---|---|---|
| run1-control-main-33f55c5 | not logged by this build | not logged by this build | **FAIL at 90 and 270**: SeekBars across the viewer; "Find focus" best at 90 | — |
| run1-fix-b59a060 (before the rebase) | PASS in all 4 states, NCC 1.00 | PASS; upright 1.00 and 0.96 at 0 and 90, not measured at 180 and 270 (text 16.0° vs 16.1°) | PASS in all 4 states; "Find focus" 0.99–1.00, Peaking flips on and back | all three FAIL |
| run2-fix-8bef9d6 (rebased on main cf04e75) | PASS in all 4 states | **FAIL**: upright NCC 0.67 at 180 (best at 0, but < 0.70); 0.71 at 270, not measured at 90 | PASS in all 4 states | all three FAIL |
| run3 (172a59f, the level text on a pill) | aborted | aborted | aborted | — |

What the parts showed, in run 1 and run 2:
- **Scale bar.** The pill is at the viewer's bottom-left of the image area, with its long side along the viewer's horizontal.
- **Level.** The level is at the viewer's top-right under the pin, clear of the readouts and the pin.
- **Sheet.** At 90, 180 and 270 the sheet lies along the viewer's bottom edge of the image area, turned. Its sliders run along the viewer's horizontal, G-UX-1 and G-UX-7 hold, and the Peaking toggle works by a tap on its node.

## The level failure in run 2

- The level's text was drawn straight over the live image. The level moves to a different screen corner at each pin, so the text crop takes in a different part of the scene each time, and the crop at 180 matched pin 0's at only 0.67.
- The same text could also be hard to read over a bright part of the scene, which is a G-UX-3 concern.
- Since 172a59f, the text sits on a dark pill like the other readouts.
- Run 3 was to check this, but it did not complete: see below. The level part is therefore **not passed on the current head**.

## Run 3 and the phone

- Run 3 stopped at its first screenshot: `adb exec-out screencap` timed out at 60 s, before the run touched the light or the pin.
- The phone then dropped off USB entirely: no adb device, and no Android USB device present on the PC.
- The display APK (main cf04e75) had been installed just before. Writing back `accelerometer_rotation` and `user_rotation` failed because the phone was gone.
- Every G-UX-15 run reads those settings first (1 and 0), and the capture never changes them.
- Run 2 had already restored the app's own state: pin on Auto, light off, peaking and zebra on.
