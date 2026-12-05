# G-UX-15 (the settings sheet, the scale bar and the level turn with the labels), 2026-12-04, test phone on its stand

The gate in `docs/gates/UX.md` was committed before run 1; it was 87448f6 after the rebase, b5cde9f before it. Its thresholds did not change. After run 2 the gate was amended on its instrument only (88a5039): the level's text is the one in the screenshot, read between capture markers. The room was dark, so the capture lit the bench with the app's torch. Capture: `android/ci/ux_audit.py <run> --g15`. Judge: `python -m holoscope.gates.ux <run> --g15`, with `--extra-turn 90` for the control. Results: `result_x0.json` and `result_x90.json` in each run folder. The judge reads the full screenshots; the folders keep JPEGs at 0.4 scale and the PNGs' SHA-256 (`screenshots_sha256.json`), as in earlier G-UX evidence, so a re-judge needs the original PNGs.

| Run (build) | Scale bar | Level | Sheet | Control: turn +90° |
|---|---|---|---|---|
| run1-control-main-33f55c5 | not logged by this build | not logged by this build | **FAIL at 90 and 270**: SeekBars across the viewer; "Find focus" best at 90 | — |
| run1-fix-b59a060 (before the rebase) | PASS in all 4 states, NCC 1.00 | PASS; upright 1.00 and 0.96 at 0 and 90, not measured at 180 and 270 (text 16.0° vs 16.1°) | PASS in all 4 states; "Find focus" 0.99–1.00, Peaking flips on and back | all three FAIL |
| run2-fix-8bef9d6 (rebased on main cf04e75) | PASS in all 4 states | **FAIL**: upright NCC 0.67 at 180 (best at 0, but < 0.70); 0.71 at 270, not measured at 90 | PASS in all 4 states | all three FAIL |
| run3 (172a59f, the level text on a pill) | aborted | aborted | aborted | — |
| run3-fix-9d58788 (head: shown tilt held, text read at the shot) | **PASS** in all 4 states, NCC 1.00 | **PASS**: upright 1.00 and 0.961 at 0 and 90; not measured at 180 and 270, where the shown text had changed from 16.3° to 16.2° | **PASS** in all 4 states; "Find focus" 0.99–1.00, Peaking flips on and back | all three FAIL |

What the parts showed, in run 1 and run 2:
- **Scale bar.** The pill is at the viewer's bottom-left of the image area, with its long side along the viewer's horizontal.
- **Level.** The level is at the viewer's top-right under the pin, clear of the readouts and the pin.
- **Sheet.** At 90, 180 and 270 the sheet lies along the viewer's bottom edge of the image area, turned. Its sliders run along the viewer's horizontal, G-UX-1 and G-UX-7 hold, and the Peaking toggle works by a tap on its node.

## The level failure in run 2

**Cause: the judge compared different digits, not different backgrounds.**

- The level logged its text at most once a second, and its last digit flickered between 16.0° and 16.1°.
- The judge took pin 0's text from the last log line, which said 16.0°, but pin 0's screenshot shows 16.1°. At 180 and 270 the screenshots show 16.0°, so the check compared a 16.0° crop with a 16.1° reference.
- At 90 the screenshot shows 16.1°, which does match pin 0's screenshot. The log said otherwise, so the judge skipped it as not measured.

The same judge on run 2's full-resolution text crops (`run2-fix-8bef9d6/level_text_crops/`, `ncc.json`):

| Pair | Digits | Backgrounds | NCC at zero turn |
|---|---|---|---|
| 90 vs 0 | 16.1 vs 16.1 | grey vs wood | 0.956 |
| 270 vs 180 | 16.0 vs 16.0 | orange vs dark wood | 0.857 |
| 180 vs 0 | 16.0 vs 16.1 | dark wood vs grey | **0.67** |
| 270 vs 0 | 16.0 vs 16.1 | orange vs grey | 0.711 |

With the same digits, different backgrounds still pass. With different digits, the score drops to the threshold.

An earlier version of this README blamed the background. That was a hypothesis, and this check does not support it.

Changes since run 2:

- **Gate instrument (88a5039).** The capture writes "capture begin" and "capture end" markers into the app's log around every screenshot. The level's text is the last level line before the begin marker. A change between the markers makes that state not measured.
- **Level (this branch).**
  - The shown tilt moves only when the tilt leaves ±0.1° of it, so the last digit no longer flickers (`LevelView.shownTilt`, `LevelTiltTest`).
  - The level logs every change of what it shows.
  - Its text sits on a dark pill like the other readouts (172a59f). That is for legibility over a bright scene; it does not fix the failure above.
- **Off-phone check.** `test_g15_level_pill_same_upright_judgement_at_every_pin` takes the phone's own scene behind the level's box at each pin, from run 2 screenshots where nothing covered that box, and draws the level text on its pill as LevelView turns it.
  - It is upright at NCC ≥ 0.95 at all four pins, and it fails at every pin when judged 90° further.
  - On the pill, other digits still score about 0.75, so the markers matter.

Run 3 (`run3-fix-9d58788/`) passes the level part on the head. Pin 0 and pin 90 showed the same text, and their upright check scored 1.00 and 0.961. At 180 and 270 the text read at the shot is 16.2°, and the screenshots show 16.2°, against pin 0's 16.3°, so those two states are not measured.

The orchestrator reported that the phone was moved at about 01:28. Run 3 started at 01:29:24. The preview's centre is the same scene in all four states (NCC 0.996–0.999 against pin 0) and a different scene from run 2 (0.052), so the whole run lies after the move: see `run_notes.json`.
## Run 3 and the phone

- Run 3 stopped at its first screenshot: `adb exec-out screencap` timed out at 60 s, before the run touched the light or the pin.
- The phone then dropped off USB entirely: no adb device, and no Android USB device present on the PC.
- The display APK (main cf04e75) had been installed just before. Writing back `accelerometer_rotation` and `user_rotation` failed because the phone was gone.
- Every G-UX-15 run reads those settings first (1 and 0), and the capture never changes them.
- Run 2 had already restored the app's own state: pin on Auto, light off, peaking and zebra on.
