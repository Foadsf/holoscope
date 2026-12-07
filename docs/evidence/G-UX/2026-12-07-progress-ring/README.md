# Shutter progress ring for runs of known length (issue #124, part 3)

Defect, from the source: the shutter drew the same quarter arc for every running capture, turned 9° per drawn frame. A run whose length is known (Stack's photos, Surface's slices, Stitch's tiles) showed no share done, and the spinner turned twice as fast on a 120 Hz screen as on a 60 Hz one.

Fix:
- **The arc.** `ShutterButton.setProgress(fraction)` draws an amber arc from the top, clockwise: `sweepDeg` = 360° × the share done, clamped to 0..1. NaN means the length is unknown, and then the spinner shows.
- **The spinner.** `spinDeg` turns the spinner by time: 540° a second, which is 9° per 60 Hz frame as before.
- **Stack:** the share is the photos taken over the photos planned. During the merge it is unknown, so the spinner shows.
- **Surface:** the share is the slices taken over the slices planned. The focus search before them and depth from focus after them have no known length.
- **Stitch:** the share is the tiles taken over the tiles in the plan.
- **The test.** `ShutterProgressTest` checks both functions. Its first commit kept today's shutter and failed.

`ring_arc.py` measures the arc on a screenshot. On main's spinner (the committed `docs/evidence/G-UX/2026-12-07-cancel-capture/run2-hand-focus/screen_B-stack.png`, taken at "Stack: photo 3 of 10"), it covers 96° (90° plus the round caps) and does not start at the top.

## Predictions (committed before the CI run of the fix and before the phone run)

The arc's round caps add about 6° to what it covers. "Photo K of 10" means K − 1 photos taken; the status read after each screenshot may be one photo later.

| Check | Main | Fix |
|---|---|---|
| CI, first commit (the test alone, today's shutter) | `ShutterProgressTest`: 2 of 3 fail | — |
| CI, all jobs | — | pass |
| Phone, Stack (focus dragged by hand, 10 photos), screenshot at "photo K of 10" | 96°, not from the top (measured above) | (K − 1) × 36° + 6° ± 10°, for K as read just before or just after; the arc starts at the top |
| Same run, a second screenshot at a later K | — | larger, by 36° a photo |
| Phone, Stitch, one tile of 9 taken | — | 40° + 6° ± 10°, starting at the top |
| Phone, logcat | — | no crash |

Three screenshots, all of the fix; main's figure comes from the screenshot already committed. Surface's arc uses the same call; it is not photographed.

## Results (SM-N950F, API 33, locked, portrait, rotation 1/0 before and after, 108 s, battery 25.7–26.7 °C), in `run1-b-ef31570/`

| Check | Result | Prediction |
|---|---|---|
| CI, test alone (run 47727418985) | `ShutterProgressTest`: 2 of 3 failed (`knownLengthShowsTheShareDone` first) | met |
| Stack, `screen_B-stack-early.png` | status read just before: "photo 5 of 10"; just after: "photo 8 of 10". The arc covers 187°, from the top (−3° to +184°, the −3° being the cap) | not met as worded: 187° is neither 150° (K = 5) nor 258° (K = 8). It is 5 photos taken (K = 6), between the two reads. A UI dump takes about 2 s, so the reads bracket the screenshot rather than date it. The arc does start at the top, and its size matches a share done inside the bracket |
| Stack, a later screenshot | not measured: the 10 photos were done 3 s after the first screenshot, before "photo 7–8" could be seen. The tap meant to cancel the rest then started a second Stack, which completed; its files were deleted with the rest | — |
| Stitch, one tile taken, `screen_B-stitch-1.png` | 46°, from the top (−3° to +43°) | met (40° + 6°) |
| Crashes | none | met |

Main's arc on the same kind of screen covers 96° and does not start at the top (`docs/evidence/G-UX/2026-12-07-cancel-capture/run2-hand-focus/screen_B-stack.png`). Surface's arc is not photographed; it uses the same call. The spinner's speed is checked by the test only: the phone runs at 60 Hz, where the old and new speeds are the same.
