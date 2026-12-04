"""Method check of gates/sfr.py (GATES.md, G-RES): on synthetic slanted edges of known Gaussian blur, f10 within 2 %."""
from __future__ import annotations

import numpy as np
import pytest

from holoscope.gates import sfr

SS = 16  # supersampling of the synthetic render


def edge(sigma_px: float, angle_deg: float, h: int = 96, w: int = 64, lo: float = 0.1, hi: float = 0.9) -> np.ndarray:
    n_y, n_x = h * SS, w * SS
    yy, xx = np.mgrid[:n_y, :n_x].astype(np.float64)
    t = np.tan(np.deg2rad(angle_deg))
    d = (xx - n_x / 2 - t * (yy - n_y / 2)) / SS * np.cos(np.deg2rad(angle_deg))
    from math import erf, sqrt
    verf = np.vectorize(erf)
    e = lo + (hi - lo) * 0.5 * (1 + verf(d / (sigma_px * sqrt(2))))
    return e.reshape(h, SS, w, SS).mean(axis=(1, 3))


def true_f(sigma_px: float, level: float) -> float:
    f = np.linspace(1e-4, 1.0, 200001)
    mtf = np.exp(-2 * (np.pi * sigma_px * f) ** 2) * np.abs(np.sinc(f))
    return float(f[np.argmax(mtf <= level)])


@pytest.mark.parametrize("sigma", [0.5, 0.8, 1.2, 2.0])
@pytest.mark.parametrize("angle", [3.0, 5.0, 8.0])
def test_f10_within_two_percent(sigma, angle):
    f, m = sfr.sfr(edge(sigma, angle))
    got, want = sfr.f_at(f, m, 0.10), true_f(sigma, 0.10)
    assert abs(got / want - 1) < 0.02, (got, want)


def test_horizontal_edge_and_mtf50():
    img = edge(1.0, 4.0).T
    f, m = sfr.sfr(img)
    assert abs(sfr.f_at(f, m, 0.5) / true_f(1.0, 0.5) - 1) < 0.02
