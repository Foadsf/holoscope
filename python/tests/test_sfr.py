"""Method check of the slanted-edge e-SFR (docs/gates/CAPTURE.md, GATES.md G-RES): synthetic edges of known Gaussian
blur, point-sampled so that the true MTF is exp(-2 pi^2 sigma^2 f^2); f10 and MTF50 recovered within 2 %."""
from __future__ import annotations

import math

import numpy as np
import pytest

from holoscope.gates import sfr

ERF = np.vectorize(math.erf)


def edge(sigma, angle_deg=5.0, size=(96, 64), lo=40.0, hi=200.0, noise=0.0, transpose=False, seed=0):
    h, w = size
    y, x = np.mgrid[0:h, 0:w].astype(np.float64)
    t = math.tan(math.radians(angle_deg))
    d = (x - (w / 2 + t * (y - h / 2))) * math.cos(math.radians(angle_deg))
    img = lo + (hi - lo) * 0.5 * (1 + ERF(d / (sigma * math.sqrt(2))))
    if noise:
        img = img + np.random.default_rng(seed).normal(0, noise, img.shape)
    return img.T if transpose else img


@pytest.mark.parametrize("sigma", [0.8, 1.2, 2.0])
@pytest.mark.parametrize("angle", [3.0, 5.0, 8.0])
def test_gaussian_edge_f10_and_mtf50(sigma, angle):
    r = sfr.esfr(edge(sigma, angle))
    f10 = math.sqrt(math.log(10) / (2 * math.pi ** 2)) / sigma
    f50 = math.sqrt(math.log(2) / (2 * math.pi ** 2)) / sigma
    assert r["f10"] == pytest.approx(f10, rel=0.02)
    assert r["mtf50"] == pytest.approx(f50, rel=0.02)
    assert r["angle_deg"] == pytest.approx(angle, abs=0.2)


def test_horizontal_edge_is_transposed():
    r = sfr.esfr(edge(1.2, 4.0, transpose=True))
    assert r["transposed"]
    assert r["mtf50"] == pytest.approx(math.sqrt(math.log(2) / (2 * math.pi ** 2)) / 1.2, rel=0.02)


def test_noise_tolerance_and_order():
    sharp, soft = sfr.esfr(edge(0.9, noise=1.0)), sfr.esfr(edge(1.8, noise=1.0))
    assert sharp["mtf50"] > 1.8 * soft["mtf50"]
    assert sharp["mtf50"] == pytest.approx(math.sqrt(math.log(2) / (2 * math.pi ** 2)) / 0.9, rel=0.05)


def test_width_10_90():
    r = sfr.esfr(edge(1.5, 5.0))
    assert sfr.width_10_90(r) == pytest.approx(2 * 1.2816 * 1.5, abs=0.3)


def test_negative_control_wrong_blur_fails():
    r = sfr.esfr(edge(1.2, 5.0))
    assert r["f10"] != pytest.approx(math.sqrt(math.log(10) / (2 * math.pi ** 2)) / 1.0, rel=0.02)


def test_res2_caps_an_edge_sharper_than_mtf10_at_nyquist():
    """Issue #99: an edge whose MTF never falls to 0.10 has f10 = NaN; R must be the grid's Nyquist, not NaN."""
    from holoscope.nn import res2
    yy, xx = np.mgrid[:128, :128]
    img = np.where(xx + 0.08 * yy > 64, 200.0, 40.0)
    r = res2.resolution(img, (slice(0, 128), slice(0, 128)), 0.01, 0.5)
    assert math.isnan(r["f10_cyc_px"])
    assert r["R_lp_mm"] == pytest.approx(50.0)


def test_nan_region_is_refused():
    """Issue #99: spec[0] <= 0 let a NaN spectrum through."""
    img = edge(1.0)
    img[10, 20] = np.nan
    with pytest.raises(ValueError):
        sfr.esfr(img)
