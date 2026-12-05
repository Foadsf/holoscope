# G-UX-18b screen parts: predictions, written before the run

Written on 2026-12-05 before any G-UX-18b run. The gate is G-UX-18b in `docs/gates/UX.md`, committed on its own in 7312ae5. The capture and judge are committed with this file: `android/ci/ux_audit.py --g18b-screen` and `python -m holoscope.gates.ux <run> --g18b`. The results go in `README.md`, compared with these lines unchanged.

**Setup.** The bench is the one Foad set up on 2026-12-05 afternoon, as it stands. The screen parts use fixed buffer points, so no ruler, focus or position is taken from any bench, and autofocus is left as it is. Dry runs only; "Save" is never tapped. The phone lock is held, the battery is below 40 °C at the start, and the rotation settings are recorded and restored.

**Builds.**
- **Head:** #58's head, this commit or a later one on the branch. The installed APK's SHA-256 goes in the run's console.
- **Control:** main eb84451's build, which has no panel.

The ruler parts (accepted check, refused check on a ruler) are not measured in this run. They are scored once on the next bench, after #62 has landed.

## Predictions, head build

1. **Entry:** PASS. "Calibrate scale" is in Measure mode and not in Live mode. The panel shows the length control, "Add drag", "Check", "Save" and "Cancel", with both handles clear of it.
2. **Length entry:** PASS. The length reads 10 mm on opening, then 15, 16, 15, 10, 5, 1 and 1 mm after +5, +1, −1, −5, −5, −5 and −5.
3. **Size hint:** PASS.
   - The short drag is 144 ± 3 preview px with "Add drag" disabled; the long one is 576 ± 3 px with it enabled.
   - These are 0.1 and 0.4 of a 1440 px preview.
4. **Refusal shows its reason:** PASS.
   - The three drags lie on the same points, so their px are equal, and their lengths are 10, 10 and 12 mm. The engine refuses for disagreement, "the drags disagree by 20.0 %" within ±0.5 %: (12 − 10) / 10, as 42 against 40 mm gave 5.1 % on the old bench.
   - The panel line equals "Not calibrated: " plus `in_app.reason`, and the report has accepted false, saved false, dry_run true and drags 3.
5. **Nothing saved:** PASS. The stored calibration's SHA-256 is the same before and after, and no report has `saved` true.
6. **Scale card:** PASS. The how-to names Measure and "Calibrate scale", with no "computer".
7. **Labels, clear of the screen, steady image:** PASS. The gesture layer's box is the same in every panel dump as in "panel".
8. **Rotation:** PASS at pins 90, 180 and 270 and back at Auto. In each, the window rotation is 0, the panel box overlaps nothing else, G-UX-1/-3/-7 pass, and the length reads 16 mm.

## Prediction, control build (main eb84451)

9. **Entry:** FAIL, with no "Calibrate scale" node. Every part that needs the panel fails with it. Nothing saved and the scale card's old text are recorded, not predicted.

A miss on any line is reported as a FAIL with its numbers, and nothing is changed and re-run to make it pass.
