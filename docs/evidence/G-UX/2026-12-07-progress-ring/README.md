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
