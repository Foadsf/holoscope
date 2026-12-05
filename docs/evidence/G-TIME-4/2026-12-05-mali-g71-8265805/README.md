# G-TIME-4 with the Vulkan merge on the test phone, build 8265805 (camera 0, 4032x3024 RAW16, Mali-G71)

Reports, commands and verdicts (`python -m holoscope.gates.raw`, `result.json`); DNGs, captures and screencaps are not committed. Session 09:57-09:59 under the phone lock, battery 26.9-28.4 °C, app and native binaries from 8265805.

- **G-TIME-4 PASS** on xraw1-5 (five 8-frame full-size bursts with DNGs): capture 439-478 ms (≤ 500 ms), result 3.74-3.96 s (≤ 5 s). Build 8324622 (CPU merge) gave 7.02-7.49 s.
- The merge ran on Vulkan in every burst: 1.90-2.01 s, of which grey images 230-266 ms and the global search 734-848 ms run on the CPU, and the GPU part (upload, tile/weight/sample kernels, read-back) 878-903 ms, including 195-214 ms of mapped-memory I/O. `merge_ms` (merge and merged DNG) 2.19-2.31 s; the frame DNGs are written meanwhile.
- The GPU merge is readied while RAW mode switches on (`merge_prepare`): 631 ms in a fresh process (xraw1), 70-86 ms after that; it ended 312-798 ms before the shutter in every burst.
- **Bit-identical to the CPU merge.** `test_vk_merge` on the Mali: 0 mismatching values of 1,530,646 over 10 bursts (uniform, bracket, default noise, odd size with per-phase black, raw split over buffers, 16 frames; one burst outside the GPU envelope falls back to the CPU); the negative control fails with 9 of 9. `merge_bench` at 4032x3024x8: 0 of 12,192,768 samples differ from the CPU merge in each of 3 reps (Vulkan 2.03-2.79 s, CPU 4.47-4.65 s, phone native). End to end: xraw1's merged DNG equals the laptop CPU merge of its frame DNGs in all 12,192,768 samples, with the same offsets and weight statistics (`bitcheck_xraw1.json`); changing one input sample by 1 DN gives 1 differing sample (`bitcheck_xraw1_negative.json`).
- G-RAW-1 PASS and G-RAW-2 PASS on xraw1.
- Geometry: gravity moved 0.163° between grav_start and grav_end (threshold 0.5°, fixed before computing; `grav_cmp.py`).
- G-RAW-3 and G-HDR-1 were run on 5276056 (`../2026-12-05-mali-g71-5276056`): 8265805 changes only buffer memory types and timing, and the parity tests above show the same merged values.
