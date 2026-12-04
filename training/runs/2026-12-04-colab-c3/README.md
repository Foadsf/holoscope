# Training run 2026-12-04 (Colab, CPU high-memory runtime)

Trains `hs_denoise_v1` and `hs_sr_v1` (`python/holoscope/nn/models/`). The runtime cloned this repository at commit e6f2aa2e0a667284e39620398521ebbab3657749 and ran `training/kaggle/run.py` for both tasks with `--steps 20000` (seed 20261204, 6000 training and 300 validation samples, simraw synthetic data only); the runtime was deleted afterwards, so these logs are the record.

- `driver.out`: the whole run, from clone and core build to both trainings.
- `denoise_log.txt`, `sr_log.txt`: training logs; `*_metrics.json`: validation results (synthetic, not phone measurements) of the baseline, the float model and the shipped integer model.
