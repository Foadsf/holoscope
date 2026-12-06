# Predictions for the #92 fix (parallel_tasks catches worker exceptions; atomic default thread count), written before any phone reading

What changes on the hot path: every `parallel_tasks` call (all CPU kernels: grey images, global search, weights and samples of the CPU merge, demosaic, sharpen, DFF, SR) now constructs one `std::exception_ptr` and one `std::mutex` and runs each worker's task loop inside one try block, and reads the default thread count with one relaxed atomic load. Nothing changes per task.

Same phone (SM-N950F), one hold, native `merge_bench --reps 3` (CPU merge and Vulkan merge of the same synthetic 4032x3024x8 burst), main against the fix branch, main first:

1. CPU merge `ms`, median of 3 reps: the fix within ±3 % of main (run-to-run noise on 2026-12-05 was 4.47-4.65 s, ±2 %). Each stage (`grey_ms`, `align_ms`, `weights_ms`, `sample_ms`) within ±5 %.
2. Vulkan merge `ms`, median of reps 2-3: within ±60 ms of main.
3. `mismatches_vs_cpu` = 0 in every Vulkan rep for both builds.
4. A difference outside these bounds is reported as measured; nothing is tuned to meet them.
