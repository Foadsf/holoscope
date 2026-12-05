# G-TIME-4, G-RAW-3 and G-HDR-1 with the Vulkan merge on the test phone, build 5276056 (camera 0, 4032x3024 RAW16)

Reports, commands and verdicts (`python -m holoscope.gates.raw`, `result.json`); DNGs, captures and screencaps are not committed. Session 09:47-09:51 under the phone lock, battery 25.0-28.3 °C, app and native binaries from 5276056.

- **G-TIME-4 FAIL** on this build. wraw2's result time is 5000.4 ms (> 5 s) and wraw6's capture time 521.5 ms (> 500 ms); wraw1, wraw4 and wraw5 pass (capture 458-488 ms, result 4.45-4.70 s). The GPU part of the merge spent 1.27-1.34 s reading and writing mapped memory: the Mali offers host-cached memory only without HOST_COHERENT, so the output was read back from uncached memory. 8265805 fixes that (`../2026-12-05-mali-g71-8265805`, G-TIME-4 PASS). wraw6 was the first burst after reinstalling the app; its merge preparation (buffers in a fresh process) ended 88 ms before the shutter. In 8265805 it runs at background priority.
- Run ids: the 16-frame G-RAW-3 run reused the id wraw3 and overwrote the 8-frame wraw3's report, so wraw6 (same session, lock still held) replaced it.
- **G-RAW-3 PASS** on wraw3 (16 frames, 30 ms, ISO 200, focus 0 D, groups 0-7 and 8-15): SNR gain of the 8-frame merge 2.83 (2.40 required) at 41.7 % of white.
- **G-HDR-1 PASS** on whdr1 (1.25/5/20 ms, ISO 100, torch, two copies): dynamic-range gain 3.28 stops (3.0 required), 0 clipped merged samples where an input was unclipped; the middle frame is 5.1 % clipped.
- G-RAW-1 PASS on wraw3; G-RAW-2 PASS on wraw1, whdr1 and wraw3.
- **Bit-identical to the CPU merge.** Every merge ran on Vulkan. The merged DNGs of wraw1, whdr1 (two bracket merges: the inverse-variance path, scale 15.95) and wraw3 (two merges) equal the laptop CPU merge of their frame DNGs in all 12,192,768 samples each, with the same offsets and weight statistics (`bitcheck_*.json`). `test_vk_merge` on the Mali: 0 mismatching values of 1,530,646, negative control 9 of 9; `merge_bench`: 0 differing samples in 3 reps.
- Geometry: gravity moved 0.210° (grav_start to grav_end) and 0.095° (grav_start2 to grav_end2), threshold 0.5° fixed before computing.
