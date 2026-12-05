# Training the learned-enhancement models

Training runs on Kaggle or Colab, never on a developer laptop. The models are small residual CNNs that refine the output of a classical baseline (`python/holoscope/nn/baselines.py`); they are exported as HSNN integer models (`docs/NN_FORMAT.md`) that the core runs bit-identically on every backend. Gates: [docs/gates/NN.md](../docs/gates/NN.md). Data: synthetic only, see [DATASETS.md](DATASETS.md).

## Run

```sh
# Kaggle (T4 GPU; --cpu when the account's GPU sessions are in use)
python training/kaggle/launch.py --owner <kaggle-user> --slug hs-nn-train-N --ref <pushed commit> --tasks denoise,sr
kaggle kernels status <kaggle-user>/hs-nn-train-N
kaggle kernels output <kaggle-user>/hs-nn-train-N -p <dir>
```

The kernel (`training/kaggle/run.py`) clones the public repository at the given commit, builds the core's C library, and runs `training/train.py` once per task. The same `run.py` runs unchanged on a Colab runtime, with the working directory moved from `/kaggle/working`. Each task writes `<name>.hsnn`, the provenance record `<name>.json` (file sha256, code commit, run link, seed, datasets, metrics) and `log.txt`.

## What `train.py` does

1. Generates training and held-out validation samples from disjoint seed ranges with `simraw` (procedural scenes through the camera-0 optics: dead leaves, card patterns with paper grain, blank paper and edges, anti-aliased and band-limited so the truth holds nothing the optics would not pass; Poisson-Gaussian noise with randomised parameters, sub-pixel burst motion), and runs the classical baseline on them. The G-NN-HAL-1 targets (fixed layouts, grain seed `simraw.HAL_GRAIN_SEED`) are never generated for training.
2. Trains the residual branch in float32 (Adam, cosine schedule) with L1 against the noise-free truth, plus `lambda_grad` × L1 of the image differences (ringing, invented edges) and `lambda_harm` × the per-pixel excess of the model's error over the baseline's (do no harm). `--sweep g:h,...` trains one model per weight pair on the same data, and `selection.json` applies the selection rule (`select()`) to them.
3. Quantises to int16 activations / int8 weights (`python/holoscope/nn/quant.py`), with activation scales from the maximum over 256 training samples × 1.25.
4. Evaluates baseline, float and integer outputs on the validation set. The integer outputs come from the core's C ABI when it built, else from the bit-identical numpy twin. All of these numbers are synthetic and are never phone measurements.

## Models

| Model | Input | Output | Layers | MAC/pixel |
|---|---|---|---|---|
| `hs_denoise_v1` | merged RGGB burst packed to 4 planes + predicted noise σ (4 planes) | denoised 4 planes (residual on the merge) | 3×3 convs 8→16→16→16→4, ReLU | 6.4 k per packed pixel |
| `hs_sr_v1` | kernel-regression 2× RGB | refined 2× RGB (residual) | 3×3 convs 3→12→12→3, ReLU | 2.0 k per output pixel |

Sizes are set by the latency budgets of G-NN-LAT on the Mali-G71, not the other way round.
