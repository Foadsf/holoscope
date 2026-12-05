# Stitch from the UI: predictions (committed before the run)

The run: the rebased #68 build on the SM-N950F. An intent arms the crop drive (nothing on the bench moves), uiautomator taps the Stitch tab and the app's shutter, then opens the gallery and taps the newest mosaic. One run, judged as it comes; nothing is tuned after it.

| # | Prediction | Pass when |
|---|---|---|
| P1 | The run completes | report status "ok", stitch.tiles 9, a `stitch_<run>.png` written |
| P2 | G-TIME-6 | timings_ms.result_ms ≤ 30000 |
| P3 | Tiles line up | stitch.seam_rms_px ≤ 1.0 |
| P4 | The tracker keeps up | stitch.tracker_lost ≤ 8 |
| P5 | Source | report and image metadata "source" are "automated" (an intent armed the run) |
| P6 | Gallery | the mosaic is listed in the gallery and opens in the viewer (its file name as the caption) |

Not measured by this run: tiles moved by hand, G-STITCH-1 (no truth length; crop tiles are digital crops of one sensor area), and pinch zoom (adb cannot pinch).
