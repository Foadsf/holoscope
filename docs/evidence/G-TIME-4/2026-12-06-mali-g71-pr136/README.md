# G-TIME-4: main (49ab070) against PR #136 (1369d34, 128-bit merge comparisons) on the test phone

One hold, 2026-12-06 17:55-17:57 (133 s), battery 22.9-24.6 °C, camera 0, 4032x3024 RAW16, Mali-G71. Predictions were committed before the run (`../PREDICTIONS-pr136.md`, 1369d34). Both APKs are local debug builds of the commits named; the native `merge_bench` is an NDK arm64-v8a android-24 Release build of the same commits. Order: bench main, bench #136, then 3 `raw_burst` runs on main's APK, then 3 on #136's. The frame and merged DNGs were deleted from the phone after each run, and the reports were kept. Afterwards the display APK was reinstalled and rotation restored to accel=1 user=0 (`run_log.txt`).

**Native merge, the same synthetic 4032x3024x8 burst** (`bench_*.txt`, Vulkan reps; rep 1 includes the pipeline warm-up):

| build | rep 1 ms | rep 2 ms | rep 3 ms | median of reps 2-3 | gpu_ms reps 2-3 | mismatches vs CPU |
|---|---|---|---|---|---|---|
| main | 2070.2 | 1695.2 | 1648.2 | 1671.7 | 891.9, 823.9 | 0, 0, 0 |
| #136 | 2143.1 | 1715.5 | 1677.5 | 1696.5 | 896.0, 915.0 | 0, 0, 0 |

#136 is 24.8 ms slower (+1.5 %) on the median of reps 2-3. The predicted bound was ≤ 150 ms, so prediction 1 holds. All of the difference is in `gpu_ms` (+47.6 ms on the same reps); `grey_ms` and `global_ms` move by run-to-run noise. Both builds are bit-identical to the CPU merge (prediction 2).

**App, 8-frame full-size bursts with DNGs** (`python -m holoscope.gates.raw --dir . --time4 g4<b>1 g4<b>2 g4<b>3`, `result_*.json`):

| build | capture ms | result ms | merge backend | merge_ms | G-TIME-4 |
|---|---|---|---|---|---|
| main | 498.4, 491.4, 480.5 | 3993.1, 3913.9, 4095.8 | vulkan ×3 | 2433.8, 2254.1, 2413.7 | PASS 3/3 |
| #136 | 414.2, 491.2, 444.7 | 3798.5, 3694.0, 3822.8 | vulkan ×3 | 2220.5, 2211.1, 2296.2 | PASS 3/3 |

Capture is ≤ 500 ms and result ≤ 5 s in all 6 runs (prediction 3). #136's result times are 195 ms lower than main's (median 3798.5 against 3993.1). That's within the predicted 250 ms, but in the direction opposite to the native bench. The app run's difference is dominated by things other than the kernel change (DNG writes run alongside the merge, and the order was fixed: main first). It isn't a speed-up from #136. The native bench is the like-for-like measure: +25 ms.
