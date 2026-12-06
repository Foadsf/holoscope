# Merge timing: main (e8feaba) against the #92 fix (9cb6bcf, parallel_tasks catches worker exceptions) on the test phone

One hold, 2026-12-06 18:16-18:17 (66 s), battery 24.1-24.4 °C, Mali-G71. Native `merge_bench --vulkan --reps 3` (3 CPU reps, then 3 Vulkan reps of the same synthetic 4032x3024x8 burst). Both are NDK arm64-v8a android-24 Release builds: main at e8feaba, the branch's base, and the fix at 9cb6bcf. Order: main, then the fix. Predictions were committed with the change, before the reading (`../PREDICTIONS-issue92.md`). No app was run; the binaries were removed afterwards, the display APK was reinstalled, and rotation restored to accel=1 user=0 (`run_log.txt`).

| | main | fix | difference | predicted |
|---|---|---|---|---|
| CPU merge ms, reps | 3354.5, 3512.1, 3113.8 | 3556.4, 3507.9, 3489.7 | | |
| CPU merge ms, median | 3354.5 | 3507.9 | +153.4 (+4.6 %) | within ±3 %: **missed** |
| grey_ms, median | 221.9 | 228.8 | +3.1 % | ±5 %: held |
| align_ms (global 882.2 / 884.9) | 1461.7 | 1472.7 | +0.8 % | ±5 %: held |
| weights_ms | 619.1 | 633.0 | +2.2 % | ±5 %: held |
| sample_ms | 993.5 | 1147.8 | +15.5 % | ±5 %: **missed** |
| Vulkan ms, median of reps 2-3 | 1650.8 | 1678.2 | +27.4 | ±60 ms: held |
| mismatches vs CPU | 0, 0, 0 | 0, 0, 0 | | 0: held |

Predictions 1 (CPU total) and its `sample_ms` stage missed; 2 and 3 held. Main's own CPU reps span 3114-3512 ms (±6 %), and its `sample_ms` spans 756-1020 ms (±15 %). That spread is wider than the ±2 % noise the predictions assumed, which was taken from the 2026-12-05 session. So three reps in a fixed order (main first) can't separate the change from noise; they also can't show that there is no slowdown. The change adds no per-task work: one `exception_ptr`, one `mutex` and one try block per `parallel_tasks` call, and one relaxed atomic load. The Vulkan path, which the app uses for Photo, RAW and HDR merges, is unchanged within its prediction. This is reported as measured; the predictions were not revised.
