# Back closes the open layer first (issue #124, part 1)

Defect, from the source: `MainActivity` handles no Back key. With the settings sheet, the scale card or Measure's calibration panel open, or a stitch session taking tiles, Back leaves the app. A stitch session is then cancelled by `onStop` ("app left").

Fix: `ui.BackOrder.first` picks what Back closes, in order: the scale card (it floats over everything), the calibration panel (it replaces the dock), the settings sheet, then a running stitch session (cancelled, as switching modes does). Back leaves the app only when nothing is open. `MainActivity.onBackPressed` applies the choice and logs `back closes <TARGET>`. The manifest does not opt in to predictive back, so `onBackPressed` is still called on API 33–35. `BackOrderTest` (JVM) checks the order; its first commit kept today's behaviour (always leave) and failed.

The other claims of #124 (shutter glyphs, press animation, frame-rate spinner, determinate progress, capture cancellation) are not in this part.

## Predictions (committed before the CI run of the fix and before the phone run)

| Check | Main (A: display build b2d4477) | Fix (B) |
|---|---|---|
| CI, first commit (the test alone, Back always leaves) | `BackOrderTest`: 2 of 3 fail | — |
| CI, all jobs | — | pass |
| Phone: settings sheet open, then Back | the app leaves: the focused window is not `MainActivity` | `MainActivity` keeps focus; the settings button's description is back to "Camera settings, …"; log `back closes SHEET` |
| Phone: scale card shown (tap the scale readout), then Back | — | the card's "Got it" node is gone; `MainActivity` keeps focus; log `back closes SCALE_CARD` |
| Phone: Stitch, one tile taken, then Back | — | `MainActivity` keeps focus; log `back closes STITCH` and the status "Stitch cancelled: Back" |
| Phone: nothing open, then Back | — | the app leaves (log `back closes LEAVE`) |

The phone is locked on its bench. Its secure lock screen shows when the app leaves; the app is started again for the next probe. The calibration panel is not opened on the phone: opening it is part of calibrating, and the bench must keep its calibration. It is checked by the test only.
