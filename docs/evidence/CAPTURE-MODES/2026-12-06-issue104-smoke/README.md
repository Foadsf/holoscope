# Issue #104 fix on the test phone: a regression check of the paths it changes (fix d3a3026)

One hold, 2026-12-06 19:42:42-19:43:17 (35 s), battery 26.0-26.1 °C, a local debug build of the fix only. The sequence is the one in `PREDICTIONS.md`, pushed with the fix before the hold, all by intent from a force-stopped app. The 23 files it created were deleted from the phone (0 left), the display APK was reinstalled, and rotation was left at accel=1 user=0 (`run_log.txt`).

| run | result | predicted |
|---|---|---|
| `photo` ×2 (`i104_photo1`, `i104_photo2`) | both `ok` | ok: **held**. The stale-image check passes this phone's own images. |
| `raw_burst` 8 frames (`i104_raw`) | `ok`, 8 frames, 0 warm-up frames, 0 restarts | ok, 8 frames, few restarts: **held** |
| `record` tonemap linear, 30 frames (`i104_rec`) | `ok`, 30 of 30 frames written, 0 dropped, `tonemap: linear` | ok: **held** |
| `photo` after `record` (`i104_photo3`) | `ok` | ok: **held** |

This shows that the changed paths still work on this phone. It does not reproduce the #104 bugs themselves. A missing stream configuration map, a photo callback that arrives after a timeout and retry, and failed RAW captures cannot be made to happen here. The phone does not report a request's tonemap, so the restored controls are not measured directly either: the photo after `record` shows only that the camera still shoots. The gallery name parsing is covered by `GalleryHeightRunTest` (JVM).
