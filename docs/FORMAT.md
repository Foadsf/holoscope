# Capture format (MCAP profile `holoscope`)

A capture is one [MCAP](https://mcap.dev) file written on the phone by the C++ core (`core/src/capture.cpp`, `core/src/mcap_writer.cpp`) and read on the host by `python/holoscope/capture.py`. The Python writer produces byte-identical files (`python/tests/test_capture_io.py`), and any MCAP reader can list its channels and dump its messages. The layout follows holoscan-core's capture format; the frame record is new because a microscope needs RAW data and per-frame sensor state.

## Records

| Record | Content |
|---|---|
| Header | profile `holoscope`, library `holoscope <version>` |
| Schema | `holoscope.FrameV1` and `holoscope.SensorEventV1`, encoding `holoscope-c-struct`; the schema data is a plain-text description of the layout below |
| Channel | `/camera/<id>/image` per camera (metadata `camera_id`), `/sensor/<name>` per Android sensor type (metadata `sensor_type`; unknown types as `/sensor/type_<n>`), message encoding `holoscope-le` |
| Message | log time = frame `t_sensor_ns` or `SensorEvent.timestamp`; publish time = arrival time in the app (`elapsedRealtimeNanos`) |
| Attachment `device.json` | phone model, Android version, the chosen camera's characteristics (sizes, focal lengths, apertures, pixel pitch, focus range and calibration, CFA, white level, colour matrices, timestamp source), sensor list |
| Attachment `session.json` | the mode, its parameters and the controls actually applied |
| Attachment `stats.json` | frames, sensor events, drops, write errors |
| Metadata `holoscope` | `run_id` |

All integers and floats are little-endian. Timestamps are signed 64-bit nanoseconds on `CLOCK_BOOTTIME` when the camera reports `SENSOR_INFO_TIMESTAMP_SOURCE = REALTIME` (`timestamp_source` 1).

## `holoscope.FrameV1` (128-byte header + payload)

| Offset | Type | Field | Notes |
|---|---|---|---|
| 0 | u32 | magic | `0x46505348` ("HSPF") |
| 4 | u16 | version | 1 |
| 6 | u16 | header_bytes | 128 |
| 8 | i64 | t_sensor_ns | `SENSOR_TIMESTAMP`: start of exposure of row 0 |
| 16 | i64 | exposure_ns | |
| 24 | i64 | frame_duration_ns | |
| 32 | i64 | rolling_shutter_skew_ns | row 0 to last row; 0 if unknown |
| 40 | i64 | frame_number | |
| 48 | i32 | iso | `SENSOR_SENSITIVITY` |
| 52 | f32 | focus_distance_diopters | `LENS_FOCUS_DISTANCE` as reported |
| 56 | f32 | focal_length_mm | |
| 60 | f32 | aperture | f-number |
| 64 | u16 ×2 | width, height | payload size in pixels |
| 68 | u32 | row_stride | bytes per payload row (the app writes compact rows) |
| 72 | u32 | pixel_format | 1 Y8; 2 RAW16 (Bayer mosaic, one little-endian u16 per photosite); 3 NV21 (Y plane, then interleaved V, U at ⌈w/2⌉ × ⌈h/2⌉); 4 RGB8 (sRGB) |
| 76 | u8 | cfa | colours of the 2 × 2 tile: 0 RGGB, 1 GRBG, 2 GBRG, 3 BGGR, 4 mono, 255 none |
| 77 | u8 | lens_state | 0 stationary, 1 moving, 255 unknown |
| 78 | u16 | white_level | RAW white level; 0 when not RAW |
| 80 | f32 ×4 | black_level | per tile position, from `SENSOR_DYNAMIC_BLACK_LEVEL` when the result has it, else the static pattern |
| 96 | f32 ×4 | wb_gains | `COLOR_CORRECTION_GAINS` R, G even, G odd, B; 0 when unknown |
| 112 | u32 | flags | bit 0 torch (result `FLASH_MODE` TORCH), 1 AE locked, 2 focus held (AF off, lens stationary at the requested distance), 3 OIS on, 4 flash fired, 5 LED requested on this frame, 6 manual exposure |
| 116 | u32 | payload_bytes | |
| 120 | f32 | gyro_norm_rad_s | ‖ω‖ at mid-exposure; NaN when unknown |
| 124 | u32 | timestamp_source | 0 unknown, 1 realtime |

## `holoscope.SensorEventV1` (40 bytes)

| Offset | Type | Field |
|---|---|---|
| 0 | i64 | t_ns (`SensorEvent.timestamp`) |
| 8 | i32 | type (Android `Sensor.TYPE_*`) |
| 12 | i32 | accuracy |
| 16 | f32 ×6 | values[0..5]; uncalibrated sensors carry their bias estimate in values[3..5] |

## Compatibility rules

- A reader rejects a frame whose magic or version it does not know, and skips channels whose schema it does not know.
- Offsets of existing fields never move. New fields need a new schema version (`holoscope.FrameV2`).
- Messages are written in arrival order; readers sort by log time.
