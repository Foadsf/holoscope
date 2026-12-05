# Retraining plan r2 (written 2026-12-04, before any r2 training run)

Why: `hs_denoise_v1` and `hs_sr_v1` fail G-NN-HAL-1 (runs 1 and 2). The SR model puts 13–16 dark minima on the bar target where the truth and the baseline have 6, with true and with estimated burst shifts alike, so it is not a train/eval alignment mismatch. The denoiser is worse than the baseline on the reticle and removes paper grain. The v1 training data explains both: card patterns had no paper grain (texture looked like noise), gratings up to 80 lp/mm were rasterised square waves whose harmonics folded into the passband, lines were binary on the fine grid, and the loss was plain L1.

## Changes

- Data (`simraw`): card patterns with anti-aliased edges, band-limited gratings and paper grain (80 % of them); blank-paper scenes with grain only (15 % of scenes); mix dead leaves 35 %, card patterns 40 %, paper 15 %, edges 10 %. Grain contrast 0–6 % RMS, spectral slope 1.0–2.0, fibre shape 0–0.8, random seeds that never equal the HAL-1 target's.
- Noise: half the samples from hs-capture's calibrated camera-0 model (shot variance 0.005114 × ISO × signal, read variance 7.62e-6 × ISO² + 1.497 DN², noise_cal run cnc1), ISO logU(50, 1600), each term jittered by logU(0.8, 1.25); half from a generic range (a logU(0.05, 5) DN, b logU(0.5, 30) DN²). v1 used a ≤ 2.0, below the phone's ISO 400–800.
- Loss: L1 + λ_grad · L1 of horizontal and vertical differences + λ_harm · mean(max(0, |model − truth| − |baseline − truth|)).
- Sweep, per task, on one dataset: (λ_grad, λ_harm) = (0, 0), (0.5, 1), (1, 4). The (0, 0) model isolates the effect of the data change.
- Unchanged: architectures and sizes (so G-NN-LAT budgets carry over), 6000 training samples, 20000 steps, seed 20261204, integer export.

## Held-out sets

- Selection set: 600 validation samples from a seed range disjoint from training (`base + 10 000 000`), with each sample's scene kind.
- Gate set: the G-NN-HAL-1 targets (fixed bar, reticle and grating layouts and the grain seed `simraw.HAL_GRAIN_SEED`, evaluator seed 7), which training never generates. It is run only on the one selected candidate per task, once, and every run is kept.

## Rule (fixed now)

1. Selection, per task (`select()` in `training/train.py`): a configuration qualifies if, on the selection set and **in every scene kind**, its integer model's mean PSNR is ≥ the baseline's and it is worse than the baseline (per-sample PSNR) on at most **10 %** of the samples (`max_harm_rate=0.10`). The qualifier with the highest overall integer PSNR is selected. No qualifier: no candidate, and that is the result.
2. The selected candidate goes back to the orchestrator only if G-NN-HAL-1 on the gate set passes (a), (c), (d) and (e); (b) is recorded and decides nothing (`docs/gates/NN.md`, instrument notes).
Why 10 %: the v1 models, which fail G-NN-HAL-1, were scored on 240 samples of the new scene mix from the selection seed range (`v1_calibration.txt`). Their mean PSNR is at or above the baseline's in every kind for both tasks, so the mean alone would pass them. Their harm rates are 0.14–0.18 in four of six kinds for each task (denoise: card lines 0.154, reticle 0.179, grating 0.143; SR: dead leaves 0.146, paper 0.152, edge 0.136). 10 % rejects v1 in both tasks. The selection rule is a screen only: G-NN-HAL-1 on the gate set decides.

3. Only then the phone, after asking the orchestrator: G-NN-DET-1, G-NN-LAT (battery below 40 °C), and the beat-the-baseline gates when phone RAW bursts exist.
