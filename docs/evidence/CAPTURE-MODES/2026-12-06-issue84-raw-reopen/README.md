# Issue #84 on the test phone: a photo after Home during a RAW burst, main (9801db4) against the fix (88ccf98)

One hold, 2026-12-06 19:05:42-19:06:20 (38 s), battery 23.7-24.0 °C. Both builds are local debug APKs. Each build ran the same sequence, written in `PREDICTIONS.md` and pushed with the fix before the hold: force-stop, `raw_burst` (8 frames) by intent, Home after 3 s, 8 s in the background, then a plain `photo` by intent, which brings the app back. Order: main, then the fix. All run files were deleted from the phone afterwards (0 left), the display APK was reinstalled, and rotation was left at accel=1 user=0 (`run_log.txt`).

| | main | fix | predicted |
|---|---|---|---|
| `raw_burst` status | ok (shutter to saved 6620 ms, merge 4172 ms, DNG 5009 ms) | ok (6341, 4190, 4943 ms) | |
| Home at | 3 s, during merge and DNG writing | the same | inside the RAW window |
| `photo` status | **failed**, warning "photo: camera not ready" | **ok**, `photo_i84_fix_photo.png` saved (capture 1101 ms) | main failed "camera not ready", fix ok: **held** |

On main, the burst's cleanup called `setRawMode(false)` after `onStop` had closed the camera. With no device it returned without clearing `rawMode`, so the reopened camera configured the RAW stream and no photo stream. With the fix, `close()` resets RAW mode, and the reopened camera takes photos. The reports are the unedited `report_*.json` files from the phone. The logcat excerpt was not captured (the script's `-T` argument was malformed), so the reports are the evidence.
