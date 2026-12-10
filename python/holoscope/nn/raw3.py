"""G-NN-RAW-3 (a) and (c) (docs/gates/NN.md): SNR gain of the learned denoiser against the classical merge.

From 16 consecutive RAW frames of a static region split into bursts A (0-7) and B (8-15), per CFA channel on
linear data: sigma_1 = std(f0 - f1) / sqrt(2); for a method X, sigma_X = std(X(A) - X(B)) / sqrt(2); gain = sigma_1 /
sigma_X. The difference cancels the scene's fixed texture. (b), resolution kept, needs the slanted-edge SFR of
G-RES and is evaluated separately.
"""
from __future__ import annotations

import numpy as np

from . import pipeline, simraw


def channel_std(diff: np.ndarray, m: int = 8) -> np.ndarray:
    crop = simraw.pack(diff)[:, m // 2:-m // 2, m // 2:-m // 2]
    if crop.shape[1] == 0 or crop.shape[2] == 0:
        raise ValueError(f"image too small for the channel_std margin {m}")
    return crop.reshape(4, -1).std(axis=1) / np.sqrt(2)


def evaluate(model: pipeline.Model, frames16: np.ndarray, noise: simraw.Noise, roi: tuple[slice, slice] | None = None
             ) -> dict:
    f = np.asarray(frames16, np.float64)
    if roi is not None:
        f = f[(slice(None),) + roi]
    if len(f) != 16:
        raise ValueError("G-NN-RAW-3 needs 16 consecutive frames")
    a, b = f[:8], f[8:]
    zero = np.zeros((8, 2))  # static scene: no alignment, as the gate prescribes
    base_a, learn_a = pipeline.denoise(model, a, noise, zero)
    base_b, learn_b = pipeline.denoise(model, b, noise, zero)
    s1 = channel_std(f[0] - f[1])
    sb = channel_std(base_a - base_b)
    sl = channel_std(learn_a.image - learn_b.image)
    gain_b, gain_l = s1 / sb, s1 / sl
    mean_b = simraw.pack(0.5 * (base_a + base_b)).reshape(4, -1).mean(1)
    mean_l = simraw.pack(0.5 * (learn_a.image + learn_b.image)).reshape(4, -1).mean(1)
    # a zero baseline mean has no relative bias: 0 when the model mean is zero too, infinite otherwise
    ratio = np.where(mean_b != 0, mean_l / np.where(mean_b != 0, mean_b, 1.0),
                     np.where(mean_l == 0, 1.0, np.inf))
    bias = np.abs(ratio - 1)
    floor = 0.85 * np.sqrt(8)
    return {
        "gate": "G-NN-RAW-3", "model": learn_a.nn_model, "nn_model_sha256": learn_a.nn_model_sha256,
        "sigma_single_dn": s1.tolist(), "gain_baseline": gain_b.tolist(), "gain_model": gain_l.tolist(),
        "a_ratio_model_over_baseline": (gain_l / gain_b).tolist(), "a_threshold_ratio": 1.10,
        "a_threshold_floor": floor, "c_mean_rel_diff": bias.tolist(), "c_threshold": 0.005,
        "pass_a": bool(((gain_l / gain_b) >= 1.10).all() and (gain_l >= floor).all()),
        "pass_c": bool((bias <= 0.005).all()),
    }
