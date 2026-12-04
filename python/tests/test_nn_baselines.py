"""The classical baselines and the synthetic burst model behave as their physics says (synthetic data only)."""
from __future__ import annotations

import numpy as np

from holoscope.nn import baselines, simraw


def flat_scene(n: int, level: float = 0.6) -> np.ndarray:
    return np.full((n, n, 3), level, np.float32)


def test_merge_of_static_flat_field_gains_sqrt_n():
    rng = np.random.default_rng(0)
    cam, noise = simraw.Camera(), simraw.Noise(a=0.5, b=4.0)
    n = (64 + 16) * simraw.FINE
    gains = []
    for _ in range(2):
        a = simraw.make_burst(rng, 64, 8, cam, noise, scene=flat_scene(n), motion_px=0.0, level_dn=300, defocus_px=0)
        b = simraw.make_burst(rng, 64, 8, cam, noise, scene=flat_scene(n), motion_px=0.0, level_dn=300, defocus_px=0)
        ma, _ = baselines.merge_raw(a.raw, noise, shifts=np.zeros((8, 2)))
        mb, _ = baselines.merge_raw(b.raw, noise, shifts=np.zeros((8, 2)))
        s1 = np.std(a.raw[0] - a.raw[1]) / np.sqrt(2)
        sm = np.std(ma - mb) / np.sqrt(2)
        gains.append(s1 / sm)
    g = float(np.mean(gains))
    assert 0.9 * np.sqrt(8) < g < 1.1 * np.sqrt(8), g


def test_shift_estimate_matches_truth():
    # A textured scene: periodic patterns and single edges are ambiguous for any global aligner.
    rng = np.random.default_rng(1)
    scene = simraw.dead_leaves(rng, (96 + 16) * simraw.FINE)
    b = simraw.make_burst(rng, 96, 6, noise=simraw.Noise(0.3, 2.0), scene=scene, level_dn=500, motion_px=1.2)
    est = baselines.estimate_shifts(b.raw)
    err = np.abs(est - b.shifts)[1:]
    assert err.max() < 0.08, (est, b.shifts)


def test_kernel_regression_beats_single_frame():
    rng = np.random.default_rng(2)
    errs_sr, errs_1 = [], []
    for _ in range(3):
        b = simraw.make_burst(rng, 64, 8, noise=simraw.Noise(0.2, 1.0), level_dn=500, motion_px=1.0)
        sr = baselines.kr_sr(b.raw, b.shifts)
        one = baselines.kr_sr(b.raw[:1], np.zeros((1, 2)))
        m = 6
        errs_sr.append(np.sqrt(np.mean((sr - b.truth_2x)[:, m:-m, m:-m] ** 2)))
        errs_1.append(np.sqrt(np.mean((one - b.truth_2x)[:, m:-m, m:-m] ** 2)))
    assert np.mean(errs_sr) < 0.8 * np.mean(errs_1), (errs_sr, errs_1)


def test_merge_rejects_moving_content():
    rng = np.random.default_rng(3)
    noise = simraw.Noise(0.5, 4.0)
    b = simraw.make_burst(rng, 64, 4, noise=noise, level_dn=400, motion_px=0.0)
    frames = b.raw.copy()
    frames[2, 20:40, 20:40] = 1000.0  # an object that appears in one frame only
    merged, neff = baselines.merge_raw(frames, noise, shifts=np.zeros((4, 2)))
    assert np.abs(merged[24:36, 24:36] - b.clean_raw[24:36, 24:36]).mean() < 40
    assert neff[24:36, 24:36].mean() < 3.2
