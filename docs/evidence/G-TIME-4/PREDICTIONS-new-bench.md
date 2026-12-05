# G-TIME-4 on the new bench: predictions and thresholds (committed before any reading on it)

Written 2026-12-05 after Foad moved the phone (about 10:05) and before any run on the new bench. Every earlier bench is training data; this run is held out. Nothing below is tuned after the post-move data is seen. A miss is reported as a FAIL with its numbers. The claims cover this bench only.

Build: 8265805 (app and native binaries), the same commands as `2026-12-05-mali-g71-8265805/command.txt`, run ids `nraw1` to `nraw5`. Nothing from the old bench carries over: G-TIME-4 uses no ROI, pin, light or exposure pick. The app's auto exposure chooses the exposure on the new scene.

## Thresholds (the gate as written, docs/gates/CAPTURE.md)

- Every one of the five 8-frame full-size bursts: capture (`shutter_to_last_frame_ms`) ≤ 500 ms and result (`shutter_to_saved_ms`) ≤ 5000 ms.
- Validity, fixed now: the phone lock is held, the battery is below 40 °C before every burst, and gravity moves ≤ 0.5° between the start and end references (`grav_cmp.py`). A run outside these is NOT MEASURED and is not judged.

## Predictions (from the old bench's 8265805 run; not gated themselves)

- Capture 430-500 ms in every burst. Old bench: 439-478 ms.
- Result 3.6-4.3 s in every burst. Old bench: 3.74-3.96 s. The scene changes only the global search, which took 734-848 ms there.
- The merge runs on Vulkan in every burst (`backend` = `vulkan`), 1.8-2.3 s.
- Bit identity:
  - `test_vk_merge` on the Mali: 0 mismatching values; `--inject-error` gives 9.
  - `merge_bench` at full size: 0 differing samples.
  - nraw1's merged DNG equals the laptop CPU merge of its frame DNGs in every sample (`check_merge_bits.py`).
