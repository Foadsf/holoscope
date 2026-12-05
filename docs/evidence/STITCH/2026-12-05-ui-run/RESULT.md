# Stitch from the UI: result

Run 20261205-214722 on the SM-N950F. The build was app/stitch 8279d93, on main a665e14. The run was judged against `PREDICTIONS.md`, committed before it. The run was armed by an intent with the crop drive, and started by a uiautomator tap on the app's shutter in Stitch mode. Nothing on the bench moved.

| # | Prediction | Measured | |
|---|---|---|---|
| P1 | status ok, 9 tiles, mosaic written | ok, 9 tiles, `stitch_20261205-214722.png` 4840 × 3630 | PASS |
| P2 | result_ms ≤ 30000 | 5584 (33.7 s from the tap) | PASS |
| P3 | seam_rms_px ≤ 1.0 | 0.14 (16 of 20 pairs used, 0 rejected) | PASS |
| P4 | tracker_lost ≤ 8 | 0 of 454 frames | PASS |
| P5 | source "automated" in the report and the image metadata | "automated" in both | PASS |
| P6 | listed in the gallery, opens in the viewer | listed; the viewer shows it with its file name (`screen_gallery.jpg`, `screen_viewer.jpg`) | PASS |

`screen_guide.jpg` shows the guide during the run. The branch was then rebased onto main 0c79c04: #69 and #70 (RAW/HDR) both touch the same shutter, mode UI and strings, and keep their own branches there. That build compiles and passes StitchTest, but was not run on the phone. Not measured: tiles moved by hand, G-STITCH-1, and pinch zoom.
