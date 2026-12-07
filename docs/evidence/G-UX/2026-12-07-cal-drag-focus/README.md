# The calibration panel judges each drag at the focus it was added at (issue #127, part 2)

Claim, found in the source while judging #127's Measure claims: the calibration panel judges every drag at the focus in use when Check or Save is pressed, not the focus each drag was added at.

From the source, at main d14730a:
- `CalDrags` keeps each drag's ends and length but not its focus.
- When Check or Save is pressed, `MainActivity.inAppCalibrate` measures every segment on the latest frame. That stamps each drag with the frame's focus at that moment.
- `InAppCalibration.evaluate` already refuses drags from more than one focus setting (`Calibration.focusMatches`, 0.02 D). From the panel, though, every drag carries the same focus, so that check never fires.
- A focus search from a stray tap near a handle, a focus drag or a nudge between drags changes the magnification. The drags placed before it are then judged, and stored if accepted, at a focus they were not placed at.

Fix:
- **`CalDrags.add`** takes the focus of the latest frame (`CalibrationHost.focusD()`, the same source the drags are measured from) and keeps it per drag.
- **The panel's check.** `InAppCalibration.atFocus` gives each measured drag its own focus. `evaluate` then refuses drags from two settings, and stores drags from one setting at that setting. The thin-lens prior is taken at the drags' focus.
- **A log line** per panel check: `calibrate drags at focus [..] D; frame focus x D`.
- **The scripted path is unchanged:** the intent's drags are all measured at once, and `atFocus(…, null)` keeps them. The intent extras, the report fields and the twin are unchanged.
- **The tests.** `InAppCalibrationFocusTest` and `CalDragsTest.eachDragKeepsTheFocusItWasAddedAt`; the first commit kept today's behaviour and failed 3 of 6.

## Predictions (committed before the CI run of the fix and before the phone run)

Phone: SM-N950F, portrait, Pin Auto. A = main d14730a, B = this fix. No calibration is saved: only Check (`dry_run` true) is pressed, and the panel is then cancelled. For each build:
1. A "+ 0.01 D" nudge sets a manual focus, F1.
2. In Measure, "Calibrate scale"; Add drag at 10 mm, +5, Add drag at 15 mm.
3. A 300 px focus drag on the image's centre column sets F2.
4. Add drag at 15 mm, then Check.

| Check | A (main) | B (fix) |
|---|---|---|
| CI, first commit (the tests alone) | 3 of 6 fail | — |
| CI, all jobs | — | pass |
| F2 − F1 | more than 0.02 D (about +0.6 D) | the same |
| Panel message after Check | "Not calibrated: the drags disagree by 33.33 % …": the three drags are judged at one focus, and the 10 mm drag disagrees | "Not calibrated: drags at more than one focus setting (F1 and F2 D)" |
| Report `in_app.focus_d` | F2 (the focus when Check was pressed) | F1 (the first drag's own) |
| Log | — | `calibrate drags at focus [F1, F1, F2] D; frame focus F2 D` |
| Report `in_app.saved` | false | false |
| Crashes | none | none |

The hold script was dry-run first with adb stubbed: a full pass, and a pass with the time guard firing at 12 s. Both restored the display build and rotation and removed the lock.

## Results, run 1 (SM-N950F, API 33, locked, portrait; hold 170 s, battery 24–26 °C), in `run1-a-d14730a-b-f50200b/`

The script was the one dry-run above, unchanged except for one regular expression: the panel's status line starts with "This drag:", so "Drags:" is now matched anywhere in it.

| Check | A (main d14730a) | B (fix f50200b) | Prediction |
|---|---|---|---|
| F1 → F2 (top readout) | 0.04 → 0.75 D | not read → 0.72 D | met (F2 − F1 > 0.02 D) |
| Panel after Check (drags 10, 15, 15 mm) | "Not calibrated: the drags disagree by 33.33 % (at most 1.0 %): check the lengths entered" | "Not calibrated: drags at more than one focus setting (0.01 and 0.72 D)" | met |
| Report `in_app.focus_d` | 0.751 D (the focus when Check was pressed) | 0.010 D (the first drag's own) | met |
| Log | no line | `calibrate drags at focus [0.0100, 0.0100, 0.7156] D; frame focus 0.716 D` | met |
| Report `in_app.saved`, `dry_run` | false, true | false, true | met |
| Crashes | none | none | met |

- **B's F1 readout was not read:** the screen read after "Calibrate scale" found no focus readout. So the 0.010 D that B recorded for its first two drags is the app's own value, not checked against the screen. The third drag's 0.716 D matches the F2 readout (0.72 D).
- **On main the drags were judged at 0.751 D, the focus when Check was pressed.** The first two were added at 0.04 D. Here the 10 mm drag's disagreement refused the check anyway. With consistent lengths, main would have judged drags from two focus settings as one.
- **Restore:** no calibration saved (both reports `saved` false, `dry_run` true), 2 new report files deleted, display build reinstalled with a matching SHA, rotation 1/0, lock removed.
