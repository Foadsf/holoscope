# Gallery viewer: time to first pixel, before and after

Foad opened a photo he had just taken and the viewer stayed black. These runs time the viewer on the test phone, with 96 photos in the app's folder. Each run opens `photo_20261205-114814.png`, a 12.3 MB PNG from the camera and the fifth-newest photo, three times, each time from a force-stop. Battery 34.1–35.9 °C. The pin was on Auto with `accelerometer_rotation` 1, `user_rotation` 0, read before and after; the display APK was reinstalled afterwards.

## Builds

- **Before** is main 870e5a1's `GalleryActivity` with two log lines and nothing else (`before-probe-870e5a1.patch`): "gallery open" at the tap, and "gallery shown full … ms" when the bitmap is set. It was built on this branch's tree with that one file replaced, so the branch's two new strings were also in it, unused. APK SHA-256 2a5cdfee….
- **After** is this branch, a4bc41b (APK SHA-256 d3fb4e64…). It logs each stage: thumbnail, preview, full.
- **Cold** deletes the app's disk thumbnail cache (`run-as … rm -rf cache/thumbs`) before each trial; **warm** keeps it.

## Probe

`android/ci/gallery_ttfp.py`. The app's log gives milliseconds from `open()`. The probe also polls raw screen captures, about 1.3 s apart on this phone, for the picture's luma. A probe time is an upper bound; for the fix it is always the first poll.

- **Idle grid**: the tap comes after the probe's dump of the grid, a few seconds after the gallery opens, when the grid has drawn.
- **Busy grid** (`--busy`): the grid is flung down twice and back up three times, 120 ms each, then the cell is tapped 0.3 s later. This queues thumbnail decodes, as scrolling the grid does.

## Results (ms from the tap, app log)

| Run | Before: black until | After: thumbnail | After: preview | After: full |
|---|---|---|---|---|
| Idle, cold | 792 / 798 / 800 | 19 / 28 / 30 | 410 / 406 / 418 | 746 / 720 / 728 |
| Idle, warm | — | 20 / 25 / 29 | 436 / 429 / 397 | 764 / 758 / 733 |
| Busy, cold | 29101 / 28800 / 28172* | 24 / 24 / 25 | 450 / 360 / 417 | 770 / 682 / 733 |
| Busy, warm | — | 9 / 28 / 36 | 363 / 437 / 404 | 695 / 773 / 746 |

\* In the third busy "before" trial, the grid had not returned to its top, and the tap opened `photo_cwide1.png`; its full view came 28172 ms after the tap. After it was shown, the probe's bands stayed at luma 16, under the level of 40, so the probe never fired.

Probe (s): before, idle 2.68 / 2.60 / 2.61 and busy 30.85 / 31.44 / timed out*. After, every trial hit at the first poll, 1.25–1.46 s.

## Not covered

Photos too large to decode at full size on this phone (the viewer then keeps the preview, which is logged), and other phones.

## Run 2, after the rebase onto main 1076c86 (predictions in `PREDICTIONS-run2.md`)

This was a busy grid on `photo_20261205-114814.png`, with every capture in the folder. Before: main 1076c86 with the log lines (APK 686d439e…). After: #67 c00883e (APK 4674a2dd…).

| Trial | Before: black until (ms) | After: first picture (ms) | After: full (ms) | After: probe (s) |
|---|---|---|---|---|
| 0 | 41039 | 11 (thumbnail) | 726 | 1.32 |
| 1 | 40872 | 441 (preview) | 780 | 2.46 |
| 2 | 40994 | 445 (preview) | 773 | 2.50 |

- The predictions for before (≥ 5000 ms), for the first picture (≤ 1000 ms) and for the full image (≤ 2000 ms) held.
- **Miss:** the probe was predicted to fire on its first poll, at 2.0 s or less. In trials 1 and 2 the first capture came back at 1.29 s and 1.30 s still dark (luma 8.6), and the probe fired on its second poll, at 2.46 s and 2.50 s.
  - That first capture was grabbed before the preview showed at 441 / 445 ms in the app's log; a capture takes about 1.2 s to come back.
- Phone: battery 28.8 °C after the run; rotation 1/0 restored; the display APK was reinstalled.
