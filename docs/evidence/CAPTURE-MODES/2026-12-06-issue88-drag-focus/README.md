# Issue #88 on the test phone: Stack after a focus drag, main (69b99bc) against the fix (c02c183)

One hold, 2026-12-06 19:32:35-19:35:07 (153 s), battery 26.0-27.4 °C, rotation held at portrait during the hold and restored to accel=1 user=0 afterwards. Both builds are local debug APKs. The sequence is the one in `PREDICTIONS.md`, pushed with the fix before the hold: force-stop and launch, tap Stack, swipe up 400 px on the preview over 400 ms (the focus drag), then tap the shutter. It was observed through the reports the app writes. The scene was the dark, low-texture bench scene. The 3 files the hold created were deleted from the phone (0 left), and the display APK was reinstalled (`run_log.txt`).

| | main | fix | predicted |
|---|---|---|---|
| reports within 90 s of the shutter | none | `report_20261206-193443.json`: stack, `ok`, 10 slices, shutter to saved 18.9 s | main none, fix a stack report: **held** |
| `focus_search` object in the stack report | (no report) | absent: no search ran before the shot | absent: **held** |
| `stack_centre_d` | | 1.149 D (stack 0.149-2.149 D) | equal to the dragged focus: **not checked**. The report does not record the drag's value separately, so it shows only that the stack was centred on the focus in use. |

On main, the drag did not count as focus set by hand. The shutter searched first, found no peak in this scene and refused the shot, which is the loop the issue describes. With the fix, the shutter kept the focus in use and shot.
