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
