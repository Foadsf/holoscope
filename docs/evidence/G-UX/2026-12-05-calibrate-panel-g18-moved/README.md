# G-UX-18 on the moved bench, run 1: NOT MEASURED, the locate prediction missed

Run 1 on the bench Foad set up on 2026-12-05. Build a21e01a, #58's head after its rebase onto main eb84451. The installed APK's SHA-256 was aa4d3c02…. The predictions in `PREDICTIONS.md` were committed in that same commit, before this run, and are compared here unchanged.

Run conditions (`run1-console.txt`):
- The phone lock was held as hs-ux.
- The battery was 37.8 °C at the start and 37.9 °C at the end.
- `accelerometer_rotation` was 1 and `user_rotation` 0, before and after.
- The display APK (main 44e0aae) was reinstalled at the end.

Dry run only: the capture stopped before any check. The stored calibration's SHA-256 was cc40538069e8b858… before and after.

## Result

Every part is **NOT MEASURED**: the locator found no ruler in the focus-search photo, so the setup stopped there (`run1-a21e01a/result.json`, `g18.json`).

| Prediction | Observed |
|---|---|
| 1. A usable ruler found with no hand marks | **MISS.** `locate_rulers` returned no ruler at all. |
| 2–7 | Not reached: the capture stops when no ruler passes. |

## What the photo and the report show

These were read after the run. They are findings, not changes to the procedure.

**The focus search did not reach this bench.** The app sweeps 6.0 to 10.0 D in 0.2 D steps (`report_g18loc.json`).
- The scores fall steadily from 7.24 at 6.2 D to 4.16 at 10.0 D, so the sharpest setting lies below 6.0 D, outside the sweep.
- The first step scored 15.02 and was reported as the peak, `peak_diopters` 6.0, at the sweep's edge.
- The old bench's sweep shows the same first-step rise (10.7, then 6.1 at the next step). There the true peak, 13.6 at 8.6 D, beat it.
- So the search reported a focus it did not find. The photo was taken at 6.0 D and is soft.

**The prior was off by about a third.** The locator names the tick pitch from the prior scale, 1000 / D / f px. With D = 6.0 it gave 49 µm/px, about 20 photo px per mm.
- This bench is farther away. The frame takes in the card, a steel rule (its 15 to 25 cm marks span roughly 1280 photo px, an estimate by eye, so about 13 px per mm) and much of the desk.
- The ticks were therefore at about 0.64 of the prior's pitch. That is outside the 0.8–1.25 the locator searches, so it was never looking at their pitch.

**The fallback would not help.** Hand marks only tell the locator where to look. The pitches it searches still come from the same prior, and the focus would still be set to 6.0 D. A fresh run with marks would fail the same way, so none was made.

Changing the prior, the focus rule or the limits now would be tuning on the held-out bench, so nothing was changed.

## What it would take

These are for the orchestrator's ruling, not done here:
- **App:** a focus search whose best score is at either end of its sweep should report no peak, not the end point. A sweep reaching below 6 D would cover a bench this far. The focus search is outside the UI.
- **Gate:** a revised setup, for example G-UX-18b, that measures when the focus search gives an interior peak and otherwise reports NOT MEASURED. It would be fixed before data and scored once on a fresh run.

## Files

`run1-a21e01a/` holds:
- the focus-search photo at 0.4 scale, with the PNG's SHA-256;
- its report, `g18.json` with the locator's output, `result.json`, the app's log and `meta.json`.
