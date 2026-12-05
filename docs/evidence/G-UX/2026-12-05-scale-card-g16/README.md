# G-UX-16 (a new user is told what the scale means and how to calibrate), 2026-12-05, test phone on its stand

The gate in `docs/gates/UX.md` was committed before run 1 (b7827d2 after the rebase onto main 55ae10c, 075e897 before it) and did not change. Capture: `android/ci/ux_audit.py <run> --g16`. Judge: `python -m holoscope.gates.ux <run> --g16 --out <run>/result.json`. The judge reads the full screenshots; the folders keep JPEGs at 0.4 scale and the PNGs' SHA-256 (`screenshots_sha256.json`), as in earlier G-UX evidence, so a re-judge needs the original PNGs. Console output of each phone session: `run1-console.txt`, `run2-console.txt` (installed APK SHA-256, battery, bench settings before and after).

The calibration on the phone (8.5 D) was not touched. Only the app's own onboarding preference was removed with `run-as` before each start. The tiers came from the Focus slider, set and read back from the focus readout: ∞ (left end, "Focus ∞"), 9.00 D (APPROX, within 0.1 D), 8.50 D (CALIBRATED, within 0.02 D). All three were reached in both fix runs (`focus_*.json`). Autofocus was switched back on at the end of each run.

| Run (build, APK SHA-256 prefix) | First run | Each tier | Labels and reach |
|---|---|---|---|
| run1-control-main-7fee8cb (5d04951f) | **FAIL**: no card, no "Got it" | **FAIL**: no tappable scale readout, no card at any tier | **FAIL**: no card dump |
| run1-fix-6e6df55 (2bdd0d55) | PASS: card at "Scale unknown", line "No scale … Autofocus not locked."; gone after "Got it" and after a restart | PASS: ∞ "No scale … Focus at infinity or unknown.", 9.00 D "Approximate scale (≈) … no calibration at 9.00 D.", 8.50 D "Calibrated scale …" | **FAIL**: an unlabelled clickable node (the card itself), and the title "Scale" measured 1.01:1 |
| run2-fix-9fc82ac (ce5e2587) | **PASS** (as run 1) | **PASS** (as run 1) | **PASS**: no small target, no unlabelled node, no text under 4.5:1; the scale readout is 48.0 dp high |

## The labels failure in run 1

- **Unlabelled node.** The card was set clickable so that a tap on it does not fall through to the preview's tap-to-focus. That made it an interactive node with no text or description (G-UX-3). Fix: the card consumes touches with a touch listener and is no longer a clickable node.
- **Contrast 1.01.** G-UX-7 takes the 95th and 5th luminance percentiles inside the node's box. The title's box spanned the card's full width (852 px) while the word "Scale" covers about 120 px of it, so both percentiles fell on the card's background. The title's colour on the card is 9.98:1 (ACCENT on SURFACE_HI). The defect was the box, which is what the gate measures. Fix: the title's box wraps its text.

The gate's thresholds and instrument were not changed between runs. The control was not rerun: its build (main 7fee8cb) and the gate are the same as in run 1.

## What a new user sees

On the first start with no calibration at the current focus, the card opens over the preview once. Its first line names the tier the readout shows and why, its second part says how to calibrate and that this runs from a computer for now (docs/MEASURE.md). "Got it" closes it for good. Later, a tap on the scale readout (now 48 dp high, with an info mark) opens and closes the same card, whose line follows the tier live.

Not measured here: the card at the pins 90/180/270 (it turns with the labels, as the sheet does in G-UX-15) and a screen reader's announcement order.
