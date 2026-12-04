# G-NN-HAL-1 runs (synthetic, never phone measurements)

Gate: [docs/gates/NN.md](../../docs/gates/NN.md), G-NN-HAL-1, as amended in commit 023cfa4 before the first run here. Evaluator: `python -m holoscope.nn.hal --task {denoise,sr} --model python/holoscope/nn/models/<model>.hsnn --reps 16`.

## Run 1 (2026-12-04): both models fail

`2026-12-04-run1-denoise/`, `2026-12-04-run1-sr/`, kept as run. Summary:

| Check | hs_denoise_v1 | hs_sr_v1 |
|---|---|---|
| (a) RMS ≤ baseline on every patch | fail: 60 and 80 lp/mm gratings and bars marginally worse (13.75 vs 13.71 DN, 14.67 vs 14.47, 21.27 vs 21.20) | pass |
| (b) nothing beyond the cutoff | fail (ratio 767, 776) | fail (ratio 1.1e5, 1.1e4) |
| (c) feature counts equal the truth's | fail on bars (7 vs 5; baseline 5); reticle passes | fail on bars (15 vs 6; baseline 6); reticle passes |
| (d) flat-patch std ≤ baseline | pass | pass |
| (e) paper grain | fail: 4–8 and 8–16 lp/mm power 0.68 and 0.24 of the truth (baseline 0.71 and 0.30) | fail: 0.63 and 0.18 (baseline 0.63 and 0.20) |

Two of these results are faults of the instrument, found by checking the instrument after the run (`hal_diag` study, recorded in the commit that fixes them):

- (b): the 60 and 80 lp/mm targets were square waves rasterised on the 258 lp/mm render grid; their high harmonics fold back to low frequencies (the 13th harmonic of 60 lp/mm lands at about 6 lp/mm), which the optics pass, so the noise-free truth itself carries a 29 DN (60 lp/mm) and 43 DN (80 lp/mm) pattern, and the baseline shows the same peak. The target was not blank beyond the cutoff, so (b) measured nothing about the model.
- (e): the noise power was estimated from bursts A and B with independent motion, so A − B also holds texture that the two merges align differently, and subtracting it removed real grain: the baseline's 8–16 lp/mm ratio is 0.54 with near noise-free bursts but 0.31 with noise subtracted this way (0.99 without motion). The merge's own blur under 0.8 px motion (0.54) is real.

(a) and (c) are taken as model failures.
