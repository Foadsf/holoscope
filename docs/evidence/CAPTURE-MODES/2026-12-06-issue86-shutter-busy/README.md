# Issue #86 on the test phone: the shutter after an interrupted focus search, main (2e1c56e) against the fix (163d149)

One hold, 2026-12-06 19:12-19:21 (9 min), battery 24.1-29.7 °C, rotation held at portrait during the hold and restored to accel=1 user=0 afterwards. Both builds are local debug APKs. The sequences are the ones in `PREDICTIONS.md`, pushed with the fix before the hold. They are driven by taps (mode tab, shutter, preview centre) from a force-stopped app, with Home by key event, and observed through the reports the app writes. The scene was dark and low-texture, so focus searches found no peak. The 6 files the hold created were deleted from the phone (0 left), and the display APK was reinstalled (`run_log.txt`).

| | main | fix | predicted |
|---|---|---|---|
| Case B: Surface, Home 1.2 s into its focus search; the interrupted run's report | none (the run never ended) | `failed`, "camera closed during the focus search" | main none, fix failed with that warning: **held** |
| Case B: second shutter press after returning | nothing within 90 s (busy) | a new surface run, `ok` | **held** |
| Case A: Stack, tap on the preview 0.5 s into the pre-shot search | the tap started its own `focus_search` run, which took over the pre-shot search's callback | the tap was refused (no `focus_search` run) | main: no stack run from either press, **held**; fix: a stack run from each press, **missed** |
| Case A: stack reports from the two presses | none | none | |

Prediction 4 missed because of the scene, not the fix. The pre-shot search found no focus peak, and a shot whose search finds no peak is refused by design ("no focus peak"). So the fix's presses search and refuse instead of shooting, and the reports cannot tell "refused for no peak" from main's "busy". What the reports do show for case A is the cause of the lockout: on main the tap's search ran and took over the shot's search; with the fix it did not. Case B shows the shutter working again after an interrupted search.
