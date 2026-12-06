# Predictions for issue #84 (RAW mode survives a camera close), written before any phone reading

Sequence, the same for both builds, on the test phone: `raw_burst` (8 frames) by intent; Home 3 s later, which runs `onStop`, so `cam.close()` lands during the burst's merge or DNG writing; 8 s in the background; the app brought back; then a plain `photo` by intent, once the camera has reopened.

1. main (9801db4): the burst's cleanup calls `setRawMode(false)` with no device, so `rawMode` stays true. The reopened camera configures the RAW stream and no photo stream, and the `photo` report ends `failed` with a warning containing "camera not ready".
2. fix: `close()` resets `rawMode`, so the reopened camera has its photo stream, and the `photo` report ends `ok` with a `photo_<run>.png` file.
3. If main's photo ends `ok` (Home landed outside the RAW window), the run does not show the bug; it is reported as such and not repeated with tuned timing beyond one retry at 2 s.
