# The shutter cancels a running Stack or Surface (issue #124, part 2)

Defect, from the source: while a capture runs, `ShutterButton.onTouchEvent` returns at once (`if (busy) return true`). A Stack of 10–24 stills or a Surface run can only be stopped by leaving the app.

Fix:
- **Cancel or commit, once.** `RunGate` gives each run one of two outcomes, decided once and atomically. `RunGateTest` checks it, including 500 races of a cancel against a commit; its first commit kept today's behaviour (no cancel) and failed.
- **The shutter.** While a Stack or Surface runs, the shutter shows a stop square, its description is "Shutter, cancel the capture", and a tap cancels. Other captures keep refusing taps.
- **Where the worker stops.** `StackCapture` checks the gate before each slice, then restores the camera's controls in its `finally`, as before. Stack and Surface check it again after the slices, and commit only right before writing their files. A cancel that arrives before the commit ends the run "cancelled", with nothing written but the report.
- **What the user sees.** The status reads "Stack cancelled; nothing saved" or "Surface cancelled; nothing saved". A cancel after the commit is refused ("Saving: too late to cancel"), so no file is left half written.
- **Surface's focus search.** A cancel during it is honoured when the search ends, before any slice.

Not in this part: Super-res and Photo RAW/HDR. Their RAW burst switches the camera's output, and their merge runs natively. Those runs keep refusing taps.

## Predictions (committed before the CI run of the fix and before the phone run)

| Check | Main (A: display build b2d4477) | Fix (B) |
|---|---|---|
| CI, first commit (the test alone, no cancel) | `RunGateTest`: `aRunningCaptureCanBeCancelled` fails | — |
| CI, all jobs | — | pass |
| Phone, Stack (10 slices): shutter tapped at "Stack: photo 3 of 10" | the tap does nothing: the run ends `ok`, and its photo files are written | the report ends `cancelled` within 10 s of the tap, with the warning "cancelled by the user"; the run's only new file is its report; log `cancel requested: stack` |
| Phone, Surface: shutter tapped 2 s after "surface: … slices" | — | report `cancelled`; only the report is new; status "Surface cancelled; nothing saved" |
| Phone, camera after each cancel: Photo mode, shutter | — | the Photo run's report is `ok` with its photo file |
| Phone, logcat | — | no crash |

The phone is locked on its bench. Every file a run creates is deleted at the end of the hold, after it has been listed and the reports read.

## Results, run 1 (SM-N950F, API 33, locked, portrait, rotation 1/0 before and after, 429 s, battery 23.7–27.9 °C), in `run1-a-b2d4477-b-1e13f72/`

- **CI, test alone** (run 47724674612): `RunGateTest > aRunningCaptureCanBeCancelled FAILED`. Prediction met.
- **Surface, B:** met. Status "surface: 25 slices 7.00–10.00 D, hold still…"; the shutter's description was "Shutter, cancel the capture". The tap gave "Surface cancelled; nothing saved". `report_20261207-015631.json` has status `cancelled` and warnings `no focus peak found …` and `cancelled by the user`. It was the run's only new file, and it was written 1.1 s after `cancel requested: surface`.
- **Stack, A and B:** not measured. "Stack: photo …" never appeared and no report was written: the run never began. With the focus not set by hand, Stack first searches for focus and refuses to shoot without a peak. On this bench the search finds none (the Surface report says so too). The cancel was never reached.
- **Photo after each cancel, B:** not measured: no report within 45 s, so no run began. The status was not logged, so the reason is not known from this run. It may be the same refusal, if the Photo format is RAW or HDR. This is the camera-after-cancel check, so run 2 repeats it with the status logged, on A as well.
- **Logcat:** no crash in A or B.

## Prediction for run 2 (committed before it)

Run 2 first logs the status line for 15 s after a Photo shutter press, on A and on B, before any other action, to find why run 1's Photo wrote no report. It then drags the focus by hand (`input swipe 719 1400 719 1100 400`), the app's own advice when no peak is found. With the focus set by hand, Stack and Photo shoot without a search.

| Check | A | B |
|---|---|---|
| Stack after the drag, shutter tapped at "Stack: photo 3 of 10" | the tap does nothing: report `ok`, photo files written | report `cancelled` within 10 s, warning "cancelled by the user", only the report new |
| Photo after the drag (B: after the Stack cancel) | — | report `ok` with its photo file |

## Results, run 2 (198 s, battery 27.8–29.0 °C), in `run2-hand-focus/`

| Check | A (main) | B (fix) | Prediction |
|---|---|---|---|
| Photo shutter before the drag | description "Shutter, take a RAW burst, …"; no report within 35 s | the same | — (diagnosis) |
| Stack after the drag (focus 1.40 / 1.39 D), shutter tapped at "Stack: photo 3 of 10" | description unchanged; the tap did nothing; `report_20261207-020010.json` `ok`, with its `photo_…png` and `capture_…mcap` | description "Shutter, cancel the capture"; status "Stack cancelled; nothing saved"; `report_20261207-020141.json` `cancelled`, warning "cancelled by the user", the only new file, 7 s after the tap; log `cancel requested: stack` | met |
| Photo after the cancel | — | `report_20261207-020204.json` `ok`, with `photo_…png`, `merged_…_g0.dng` and `gyro_…csv` | met |
| Crashes | none | none | met |

- **Why run 1's Photo wrote no report.** The phone's Photo format is RAW. With the focus not set by hand, a RAW shot searches for focus first, and without a peak it does not begin. That is the same refusal as Stack's, on A as on B. The status line was not captured by the dumps, so the refusal message itself is not recorded.
- **The stop square.** `screen_B-stack.png` (the one screenshot of this PR) shows it inside the shutter, with the spinner.
- **The camera after the Surface cancel** (run 1) is not measured. The Photo shot after it did not begin, because of the refusal above, not the cancel. After the Stack cancel, the camera took the next shot.

## Summary

| Item | Verdict |
|---|---|
| Test red on main's behaviour (CI run 47724674612) | met |
| Stack: the shutter cancels; report `cancelled`; nothing written but the report | met (run 2) |
| Surface: the same | met (run 1) |
| Main ignores the tap and writes its files | met (run 2, A) |
| Camera usable after a cancel | met after Stack; not measured after Surface |
| Super-res, Photo RAW/HDR | not cancellable in this part (still refuse taps) |
