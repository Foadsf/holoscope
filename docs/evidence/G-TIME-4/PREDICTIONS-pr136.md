# G-TIME-4 predictions for PR #136 (128-bit merge comparisons), written before any phone reading

Same phone (SM-N950F, Mali-G71), same session, main (49ab070) against #136 (4142ad2), 3 runs each, in this order: native `merge_bench --vulkan --reps 3` (the same synthetic 4032x3024x8 burst), then the app's `raw_burst` with 8 full-size frames and DNGs.

What changed on the GPU: the weight kernel's two early comparisons and each of its up to 8 search steps use a 4-word 64x64 multiply and a 128-bit compare instead of one 64x32 multiply and a 64-bit compare; the tile kernel's one comparison per tile likewise. The sample kernel and the CPU stages (grey images, global search) are unchanged.

Predictions:

1. `merge_bench` Vulkan `ms` (reps 2-3; rep 1 includes the pipeline warm-up): main 1.9-2.3 s as on 2026-12-05. #136 is at most 150 ms slower than main per rep, as the median over reps 2-3. `gpu_ms` carries the whole difference; `grey_ms` and `global_ms` are unchanged within run-to-run noise (±60 ms).
2. `merge_bench` `mismatches_vs_cpu` = 0 in every rep for both builds.
3. App `raw_burst`: capture (`shutter_to_last_frame_ms`) unchanged, ≤ 500 ms for both. Result (`shutter_to_saved_ms`) for #136 within 250 ms of main's, and ≤ 5 s: G-TIME-4 PASS for both builds, 3 of 3 runs each.
4. If #136's result time exceeds 5 s in any run, or its merge is more than 150 ms slower than main's, that is reported as measured; the gate is not changed.
