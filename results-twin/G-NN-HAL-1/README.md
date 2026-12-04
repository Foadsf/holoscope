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

## Run 2 (2026-12-04): both models fail

`2026-12-04-run2-denoise/`, `2026-12-04-run2-sr/`, same models, gate and settings as run 1, after the instrument fixes of commit 14dd42c: the 60 and 80 lp/mm targets are band-limited (their noise-free truth now has a std of 0.002–0.004 DN, `truth_std_dn` in each result), and the grain pairs A and B share their motion, so A − B holds noise only. Each (b) result now also records the baseline's ratio on the same bursts.

| Check | hs_denoise_v1 | hs_sr_v1 |
|---|---|---|
| (a) RMS ≤ baseline on every patch | fail: reticle 46.60 vs 43.84 DN, bars 17.75 vs 17.70; better on all gratings | fail: 24 lp/mm grating 108.55 vs 107.38 DN; better on the other five patches (bars 16.4 vs 38.2, reticle 32.3 vs 73.7) |
| (b) nothing beyond the cutoff (≤ 3 × flat) | 60 lp/mm pass (1.59); 80 lp/mm fail (3.59, the baseline also 3.59) | 60 lp/mm fail (3.09, the baseline 5.71); 80 lp/mm pass (2.05, the baseline 3.05) |
| (c) feature counts equal the truth's | fail on bars (6 vs 5; the baseline also 6); reticle passes (24) | fail on bars (15 vs 6; the baseline 6); reticle passes (27) |
| (d) flat-patch std ≤ baseline | pass (4.54 vs 5.03 DN) | pass (2.44 vs 2.66 DN) |
| (e) paper grain | fail: band powers 0.94 / 0.71 / 0.30 of the truth (2–4 / 4–8 / 8–16 lp/mm; limit 0.80–1.25), the baseline 0.94 / 0.75 / 0.37; kurtosis and NCC pass | fail: 0.91 / 0.62 / 0.18, the baseline 0.91 / 0.62 / 0.20; kurtosis, NCC and the 16–32 lp/mm limit pass |

Reading of run 2:

- The SR model invents structure: 15 bar minima where the truth and the baseline have 6. This alone fails it.
- The denoiser is worse than the baseline on the reticle (a) and removes more grain than the baseline in the 4–16 lp/mm bands (e).
- (e) also fails for the baseline: the merge itself, under 0.8 px of motion, keeps only 0.37 (denoise grid) and 0.20 (2 × grid) of the 8–16 lp/mm grain power. The gate's absolute 0.80 limit applies to the model regardless; a model refining this baseline would have to restore grain the merge removed.
- (b) on blank truth: the baseline exceeds 3 × in three of the four cases (3.59, 5.71, 3.05) although nothing beyond the cutoff reaches the sensor, so the false-alarm level of (b) on these pipelines is not established; its instrument test (`test_beyond_cutoff_ratio_flags_an_alias_grating_and_passes_noise`) uses white noise, not merged bursts. The model's (b) results are recorded as computed and are not used to clear or condemn either model; (a), (c) and (e) decide the verdict.

Neither model ships. The gate is unchanged.
