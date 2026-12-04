# RAW bursts and DNG

The `raw_burst` action captures N consecutive RAW_SENSOR frames with identical settings and writes each as an uncompressed DNG, plus their exact merge. Gates: G-RAW-1/2/3 and G-TIME-4 ([GATES.md](GATES.md)); judge: `python -m holoscope.gates.raw` (`holoscope-gate-raw`).

## Intent

```sh
adb -s <phone> shell am start -n io.github.foadsf.holoscope/.MainActivity --es action raw_burst --es run_id R \
    [--ei n 8] [--ef focus_d D] [--ei exposure_us E --ei iso I] [--ez torch true] [--ez raw_preview false] [--ez shading_map true]
```

- `n`: 1 to 8 frames (default 8).
- Exposure: `exposure_us` with `iso` sets it manually; without them the auto exposure's current values are locked for the burst. Focus: `focus_d` holds the lens at D diopters; without it the AF's current distance is held. Frame duration is the shortest the full-size RAW stream allows (33.3 ms on the SM-N950F).
- `raw_preview` (default true) also draws the burst on the preview; `shading_map` (default false) asks for the lens shading map. Both exist to diagnose a camera pipeline; on the test phone neither removed the skipped sensor slots described below.

Files in the app's files directory: `raw_<run>_<i>.dng` per frame, `rawmerge_<run>.dng` for n ≥ 2, and `report_<run>.json` (schema `holoscope.report/1`). The report holds, per frame, the sensor timestamp and interval, requested and actual exposure, frame duration, sensitivity and focus, the black level and AsShotNeutral written, and when the image and the capture result reached the app; under `raw`, the stream (size, CFA, white level, black-level source, orientation, minimum frame duration, stall), the colour matrices and illuminants, and how the burst went (buffers prepared, warm-up frames, restarts, camera-thread load). Timings: `configure_ms` (session with RAW), `capture_ms` (burst request to the last frame received), `merge_ms`, `save_ms`, `shutter_to_saved_ms`.

On a camera without a RAW_SENSOR stream, or one that refuses RAW in its stream combination, the session falls back to its stream set without RAW and the report ends `failed` with the warning `raw: this camera has no usable RAW_SENSOR stream`. The emulator test (`android/ci/emulator_test.sh`) checks that ending, and that a photo still works afterwards.

## DNG

One IFD, the image in a single 16-byte-aligned strip of little-endian 16-bit samples, DNG 1.4 (backward 1.1). Tags: CFA pattern from `SENSOR_INFO_COLOR_FILTER_ARRANGEMENT`; black level per CFA position (`BlackLevelRepeatDim` 2 × 2) from the capture result's `SENSOR_DYNAMIC_BLACK_LEVEL` where the device reports it (API 28+), else the static `SENSOR_BLACK_LEVEL_PATTERN`; white level; `AsShotNeutral` from `SENSOR_NEUTRAL_COLOR_POINT`; `ColorMatrix1/2`, `CameraCalibration1/2`, `ForwardMatrix1/2` and the two reference illuminants from the camera characteristics (the second set only on dual-illuminant cameras); `Orientation` from the sensor orientation (90° → 6); exposure time, f-number, ISO and focal length. `ImageDescription` holds the app's image metadata as JSON (`holoscope.image/1`: scale, plane model, gravity, tilt), as the PNG's iTXt does for photos.

`core/src/dng.cpp` writes the file and `python/holoscope/dngio.py` writes the same bytes from the same inputs (`python/tests/test_dng.py`), so host tools and tests can synthesise DNGs identical to the app's. Rationals round as floor(v · den + ½) with fixed denominators (black level 1/1000, matrices 1/10000, AsShotNeutral 1/10⁶, exposure 1 µs).

The merge is the exact integer mean of the frames scaled by 2⁴: (Σ frames · 16 + n/2) / n per pixel, the same on every thread count; its black and white levels are scaled by 16 too, so a raw converter reads it like any DNG with four more bits. It assumes the frames are aligned: the phone on its stand, a static subject. Alignment of hand-held bursts belongs to the super-resolution mode.

## What the test phone taught

Measured on the SM-N950F (camera 0, 4032 × 3024, GRBG, white 1023), and built into the app for every phone:

- **Black level.** The camera reports a static black level of 0 and no dynamic one. A 100 µs exposure at ISO 100 (about 0.5 DN of signal) gives half the samples exactly 0 and a median of 0–1 DN: the data has its pedestal removed and the negative half of the read noise clipped, so 0 is right. Consequence: in deep shadows the merge's mean is biased upward (clipped noise averages above zero); it is unbiased where the signal is a few noise sigmas above zero.
- **Burst mode.** `captureBurst` taking over from the repeating preview request skipped one or two sensor slots in the first frames of every burst (66.6 and 99.9 ms gaps at 33.3 ms), with or without the preview target or the shading map. The app instead streams RAW in the repeating request while in RAW mode and, on the shutter, switches it to the locked manual request; frames count once their capture result shows the requested exposure, sensitivity and focus, so frames already in the pipeline with those settings count too. A gap of more than 1.5 frame durations between kept frames starts the burst over (at most three times, reported as `restarts`).
- **Buffer allocation.** The first burst after the session starts still skipped slots while the camera allocated its 24 MB RAW buffers. `CameraCaptureSession.prepare` (API 23+) allocates them when RAW mode starts (`prepare_ms`, 0.1–0.5 s), and RAW joins the repeating request only once they exist.
- **Uncached buffers.** Camera buffers are mapped uncached for the CPU, where 2-byte reads each cost a bus transaction: writing one DNG took 1.9 s, the merge 2.2 s, and a 640 × 480 focus score 36 ms. Every reader of camera memory now copies whole rows first (one `memcpy` per row): 92 ms per DNG, 0.2 s for the merge.
- **Camera thread.** The focus and exposure statistics of the analysis stream ran on the camera thread and, at 36 ms a frame, left it no idle time: capture results and the burst request waited behind them (0.25 s). They now run on their own thread; the camera thread spends under 1 ms per callback.

With these, eight frames come 33.3 ms apart, the last is received 0.3 s after the shutter, and all files are written 1.3–1.5 s after it ([evidence](evidence/G-RAW/2026-12-04-cam0-4032x3024-burst8/)).
