"""Quantiser exactness and gate-helper behaviour (fast; synthetic inputs)."""
from __future__ import annotations

import numpy as np
import pytest

from holoscope.nn import engine, hal, quant


def test_requant_params_are_accurate_and_valid():
    for real in [1e-6, 1 / 127, 0.01, 0.2, 0.4999]:
        m, s = quant.requant_params(real)
        assert 0 <= m < 2**31 and 32 <= s <= 62
        assert abs(m / 2.0**s / real - 1) < 1e-8
    with pytest.raises(ValueError):
        quant.requant_params(0.6)


def test_residual_identity_is_exact():
    rng = np.random.default_rng(0)
    tiny = [quant.FloatConv(np.full((8, 8, 3, 3), 1e-12), np.zeros(8), True),
            quant.FloatConv(np.full((4, 8, 3, 3), 1e-12), np.zeros(4), False)]
    m = quant.build_residual_model(tiny, 1 / 16384, [1 / 32767], 4)
    x = rng.integers(-32768, 32768, size=(8, 13, 17)).astype(np.int16)
    assert np.array_equal(engine.run(m, x), x[:4])


def test_quantised_model_tracks_float():
    rng = np.random.default_rng(1)
    convs = [quant.FloatConv(rng.normal(0, 0.2, (8, 3, 3, 3)), rng.normal(0, 0.01, 8), True),
             quant.FloatConv(rng.normal(0, 0.1, (3, 8, 3, 3)), rng.normal(0, 0.01, 3), False)]
    s_in = 1 / 16384
    x = rng.uniform(0, 1, (3, 20, 20))
    # Float reference of the same network (zero padding).
    h = np.zeros((8, 20, 20))
    xp = np.pad(x, ((0, 0), (1, 1), (1, 1)))
    for ky in range(3):
        for kx in range(3):
            h += np.einsum("oc,chw->ohw", convs[0].w[:, :, ky, kx], xp[:, ky:ky + 20, kx:kx + 20])
    h = np.maximum(h + convs[0].b[:, None, None], 0)
    y = np.zeros((3, 20, 20))
    hp = np.pad(h, ((0, 0), (1, 1), (1, 1)))
    for ky in range(3):
        for kx in range(3):
            y += np.einsum("oc,chw->ohw", convs[1].w[:, :, ky, kx], hp[:, ky:ky + 20, kx:kx + 20])
    y = x + y + convs[1].b[:, None, None]
    m = quant.build_residual_model(convs, s_in, [1.25 * h.max() / 32767], 3)
    yi = engine.run(m, np.round(x / s_in).astype(np.int16)).astype(np.float64) * s_in
    err = np.abs(yi - y)  # int8 weights carry ~1/254 relative error per weight
    assert err.max() < 1e-2 and err.mean() < 2e-3, (err.max(), err.mean())


def test_minima_counts_features_not_noise():
    x = np.arange(200, dtype=np.float64)
    p = 100.0 - sum(30 * np.exp(-0.5 * ((x - c) / 3) ** 2) for c in (50, 100, 150))
    rng = np.random.default_rng(2)
    assert hal.minima(p, 5.0) == 3
    assert hal.minima(p + rng.normal(0, 0.5, 200), 3 * 0.5 * 2) == 3
    assert hal.minima(np.full(200, 100.0) + rng.normal(0, 0.5, 200), 3.0) == 0
