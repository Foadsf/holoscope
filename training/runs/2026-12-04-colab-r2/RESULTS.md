# Retraining r2: results (2026-12-05)

Every number here comes from the synthetic held-out selection set (simraw twin, 600 samples from the disjoint seed range). None is a phone measurement. The rule in `PLAN.md` was fixed before these runs and is applied unchanged.

Runs: Colab CPU high-memory runtimes, repository commit `a41d7f165e3634a6f3c42ca422f59c3e39e069e4`, `--steps 20000 --sweep 0:0,0.5:1,1:4`. Outputs are in `denoise/` and `sr/`: models (`.hsnn`, `.json`), per-configuration `*.metrics.json`, `metrics.json`, `selection.json`, `log.txt`, and the driver log.

## Outcome

**No configuration qualifies in either task, so there is no r2 candidate.** Per rule 2, G-NN-HAL-1 was not run on the gate set, and nothing goes to the phone.

Every configuration beats the baseline's mean PSNR in every scene kind. Every configuration fails the harm-rate limit (at most 10 % of samples worse than the baseline) in at least one kind.

## Denoise (baseline: merge_raw)

Harm rate per kind. Values above 0.10 fail. Mean PSNR gain over the baseline (dB) is in brackets.

| config (λ_grad, λ_harm) | dead leaves | card lines | card reticle | card grating | paper | edge | overall int PSNR |
|---|---|---|---|---|---|---|---|
| (0, 0) | 0.058 [+0.75] | **0.127** [+1.21] | 0.056 [+1.16] | **0.169** [+5.36] | 0.043 [+6.86] | 0.000 [+7.55] | 46.77 |
| (0.5, 1) | 0.019 [+0.72] | **0.101** [+0.78] | 0.042 [+0.73] | **0.146** [+2.40] | 0.011 [+3.33] | 0.000 [+3.61] | 45.26 |
| (1, 4) | 0.048 [+0.65] | 0.076 [+0.71] | 0.014 [+0.79] | **0.169** [+2.49] | 0.022 [+3.35] | 0.000 [+3.45] | 45.24 |

The baseline's overall PSNR is 43.59 dB. Card gratings are the binding failure for all three configurations. On average they gain the most there, yet about one grating sample in six is worse than the baseline. The hinge loss pushes the card-lines harm rate down (0.127, then 0.101, then 0.076), but it does not move the grating harm rate.

## Super-resolution 2× (baseline: kr_sr)

| config (λ_grad, λ_harm) | dead leaves | card lines | card reticle | card grating | paper | edge | overall int PSNR |
|---|---|---|---|---|---|---|---|
| (0, 0) | **0.420** [+0.04] | 0.000 [+6.44] | 0.014 [+3.93] | 0.045 [+2.44] | 0.022 [+2.79] | 0.000 [+4.47] | 42.63 |
| (0.5, 1) | **0.309** [+0.14] | 0.000 [+6.69] | 0.014 [+3.74] | 0.034 [+2.34] | 0.022 [+2.67] | 0.000 [+4.54] | 42.65 |
| (1, 4) | **0.401** [+0.07] | 0.000 [+5.72] | 0.014 [+2.99] | **0.146** [+0.72] | **0.172** [+0.49] | **0.115** [+1.83] | 41.55 |

The baseline's overall PSNR is 40.05 dB. Dead leaves is the binding failure. The mean gain there is 0.04–0.14 dB, and 31–42 % of the samples are worse than the baseline. That is worse than v1's 0.146 on the same kind (`v1_calibration.txt`). The heaviest hinge weight (1, 4) also fails gratings, paper and edges.

## Reading

These are observations, not changes to the r2 rule.

- Denoise: the harm is concentrated in band-limited gratings. The data change helps the mean but does not stop a minority of grating samples from being degraded.
- SR: on natural texture (dead leaves), the residual over kr_sr adds almost nothing on average and loses on many individual samples, so the model is close to a coin flip against the baseline there. The card and edge gains are large.
- Any r3 needs its own plan, written and committed before its first run, with the r2 selection set kept as-is so the results stay comparable.
