# G-UX-18b screen parts, run 1: every screen part passes on #58's head; one predicted reason missed

The gate is G-UX-18b in `docs/gates/UX.md` (7312ae5). The predictions are in `PREDICTIONS.md`, committed with the capture and judge in 0d52f53 before any run, and compared here unchanged. Capture: `android/ci/ux_audit.py <run> --g18b-screen`. Judge: `python -m holoscope.gates.ux <run> --g18b --out <run>/result.json`.

The bench is the one Foad set up on 2026-12-05 afternoon, as it stood. The screen parts use fixed buffer points, and autofocus was left on, as the setup says.

Run conditions (`run1-console.txt`): both builds ran in one phone session under the hs-ux lock.
- The battery was 38.8 °C at the start and 39.5 °C at the end.
- `accelerometer_rotation` was 1 and `user_rotation` 0, before and after.
- The display APK (main 44e0aae) was reinstalled at the end.

Dry runs only: "Save" was never tapped. The stored calibration's SHA-256 was cc40538069e8b858… before and after both builds.

| Build (APK SHA-256 prefix) | Entry | Length entry | Size hint | Refusal reason | Nothing saved | Scale card | Labels | Clear of screen | Steady image | Rotation |
|---|---|---|---|---|---|---|---|---|---|---|
| run1-control-eb84451, main (a3b08831) | **FAIL**: no "Calibrate scale" | FAIL | FAIL | FAIL | PASS | FAIL | FAIL | FAIL | FAIL | FAIL |
| run1-head-faabcf2, #58's head (aa4d3c02) | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS |

The head APK was built from 0d52f53. faabcf2 changes only the capture, so the app is the same: its APK SHA-256 is that of a21e01a's build.

The ruler parts (the accepted check and the refused check on a ruler) are **NOT MEASURED** here. Under G-UX-18b they are scored once, on the next bench, after #62 has landed. G-UX-18's moved-bench run 1 (`../2026-12-05-calibrate-panel-g18-moved/`) is NOT MEASURED for the same reason.

## Predicted against observed

| # | Predicted | Observed |
|---|---|---|
| 1 | Entry PASS | PASS: "Length 10 mm", every control present, both handles clear of the panel |
| 2 | 10, then 15, 16, 15, 10, 5, 1, 1 mm | Exactly that |
| 3 | Short drag 144 ± 3 px disabled; long 576 ± 3 px enabled | 144 px disabled; 578 px enabled |
| 4 | PASS, with the reason "the drags disagree by 20.0 %" (±0.5) | Part **PASS**; the predicted reason **MISSED** (see below) |
| 5 | Calibration hash unchanged, nothing saved | Unchanged; no report has `saved` true |
| 6 | Card names Measure and "Calibrate scale", with no "computer" | Yes |
| 7 | Labels, clear of the screen and steady image PASS | PASS; the gesture layer stays at [0, 0, 1440, 2094] in every panel dump |
| 8 | Rotation PASS at 90, 180, 270 and Auto | PASS. In each, window rotation is 0, the panel overlaps nothing, G-UX-1/-3/-7 pass, and the length reads 16 mm |
| 9 | Control: Entry FAIL | FAIL: no "Calibrate scale"; the card still says to calibrate from a computer |

**The miss on 4.** The panel read "Not calibrated: needs a manual focus (autofocus is on)". That is exactly the report's `in_app.reason`, so the part passes. The report has accepted false, saved false, dry_run true and drags 3, with segments of 576.2 px each.
- I predicted the disagreement reason (20 %). The engine checks for a manual focus first, and this setup leaves autofocus on.
- Disagreement over the entered lengths was therefore not reached in this run, and is not claimed. It passed on the old bench in run 4 (5.11 %), for the old head only.

## Seen, outside this gate

**Live focus.** The live view's autofocus read 3.67 D on this bench, about 270 mm. That is well below the focus search's 6–10 D sweep, which matches G-UX-18's moved-bench finding.

**Measure readouts.** At pin 90 the measurement status line ("no measurement: focus 3.67 D is outside the calibra…") stays horizontal, is cut off at the turned readouts, and butts against the exposure pill. This is the Measure-mode readout overlap already noted in G-UX-18's evidence. Only interactive nodes are checked for overlap, so no gate catches it yet.

## A capture error before this run

The first attempt (`try0-console.txt`) ran the default state capture instead, because `--g18b-screen` was wired only under `--g18`. It produced no G-UX-18b data, and its dumps are not used. The fix (faabcf2) was checked with the run functions stubbed, and the run above is the second attempt. The predictions, gate and judge did not change between the two.

The folders keep JPEGs at 0.4 scale and the PNGs' SHA-256, as in earlier G-UX evidence. The labels contrast needs the original PNGs to re-judge.
