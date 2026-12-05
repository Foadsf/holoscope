"""Shake model twin (ShakeModel.java) and the G-SHAKE-1 clock-offset estimate on a synthetic vibrated burst."""
from __future__ import annotations

import math

import numpy as np
import pytest

from holoscope import shake


def gyro_const(wx=0.0, wy=0.0, n=101, step=2_000_000):
    t = np.arange(n, dtype=np.int64) * step
    w = np.zeros((n, 3))
    w[:, 0], w[:, 1] = wx, wy
    return shake.Gyro(t, w)


def test_path_matches_java_model():
    b = shake.path(gyro_const(wx=0.1), 50_000_000, 60_000_000, 3000, 90)
    assert b.extent_px == pytest.approx(3.0, abs=1e-6)
    assert b.rms_px == pytest.approx(3.0 / math.sqrt(12), abs=1e-6)
    assert (b.du, b.dv) == pytest.approx((3.0, 0.0), abs=1e-6)
    c = shake.path(gyro_const(wy=0.1), 50_000_000, 60_000_000, 3000, 90)
    assert c.dv == pytest.approx(-3.0, abs=1e-6)
    assert shake.rms_along(b, (1.0, 0.0)) == pytest.approx(b.rms_px, rel=1e-9)
    assert shake.rms_along(b, (0.0, 1.0)) == pytest.approx(0.0, abs=1e-9)
    assert shake.path(gyro_const(), 190_000_000, 210_000_000, 3000) is None


def test_path_of_an_oscillating_rate_is_its_angle_not_omega_t_f():
    """A vibrator buzz (157 Hz on the test phone's gyro) has a high rate but a small angle: the image moves by the
    angle's peak-to-peak f * 2 w0 / (2 pi f_vib), not by w0 * t_exp * f. Checked against the analytic sine path,
    densely sampled (exact within 1 %) and at the phone's 500 Hz gyro rate. At 500 Hz a 157 Hz buzz has about 3
    samples per cycle and the trapezoid path loses part of its extent (0.51 against 0.84 px in this window): a known
    limit of the model at that rate, bounded here, not a unit error."""
    f_px, w0, fv, t0, t1 = 3071.0, 0.15, 157.0, 50_000_000, 60_000_000  # 10 ms exposure
    for step in (100_000, 2_000_000):  # 10 kHz and 500 Hz
        t = np.arange(0, 200_000_000, step, dtype=np.int64)
        w = np.zeros((len(t), 3))
        w[:, 0] = w0 * np.cos(2 * np.pi * fv * t * 1e-9)
        b = shake.path(shake.Gyro(t, w), t0, t1, f_px, 90)
        tt = np.linspace(t0, t1, 20001) * 1e-9
        u = f_px * w0 / (2 * np.pi * fv) * (np.sin(2 * np.pi * fv * tt) - np.sin(2 * np.pi * fv * tt[0]))
        exact = float(np.max(np.abs(u)))
        if step == 100_000:
            assert b.extent_px == pytest.approx(exact, rel=0.01)
        else:
            assert 0.5 * exact <= b.extent_px <= 1.05 * exact
        assert b.extent_px <= 1.05 * f_px * 2 * w0 / (2 * np.pi * fv)
        assert b.extent_px < 0.25 * w0 * (t1 - t0) * 1e-9 * f_px  # far below the constant-rate estimate


def test_kernel_is_a_normalised_line():
    b = shake.path(gyro_const(wx=0.1), 50_000_000, 70_000_000, 3000, 90)  # 6 px line along u
    k = shake.kernel(b)
    assert k.sum() == pytest.approx(1.0)
    ys, xs = np.nonzero(k > 1e-3)
    assert xs.max() - xs.min() >= 5 and ys.max() - ys.min() <= 1


def blur_rows(img, sigmas):
    """Blur each band of rows along x with its own Gaussian (a crude rolling-shutter blur)."""
    out = np.empty_like(img)
    h = img.shape[0]
    n = len(sigmas)
    for b, s in enumerate(sigmas):
        rows = slice(b * h // n, (b + 1) * h // n)
        if s < 0.05:
            out[rows] = img[rows]
            continue
        r = int(4 * s) + 1
        x = np.arange(-r, r + 1)
        k = np.exp(-0.5 * (x / s) ** 2)
        k /= k.sum()
        pad = np.pad(img[rows], ((0, 0), (r, r)), mode="edge")
        out[rows] = np.stack([np.convolve(row, k, mode="valid") for row in pad])
    return out


def test_offset_recovered_from_a_vibrated_burst():
    rng = np.random.default_rng(1)
    # gyro at 500 Hz; the vibrator on/off in 70 ms blocks: 170 Hz rotation about x, 1 rad/s (about 3 px of blur)
    t = np.arange(0, 2_500_000_000, 2_000_000, dtype=np.int64)
    on = ((t // 70_000_000) % 3 == 0)
    w = np.zeros((len(t), 3))
    w[:, 0] = on * 1.0 * np.sin(2 * np.pi * 170 * t * 1e-9)
    g = shake.Gyro(t, w)
    true_offset = 7_000_000
    tex = rng.normal(0, 30, (96, 160)).cumsum(axis=1) % 255
    timing, imgs = [], []
    for k in range(60):
        ft = shake.FrameTiming(t_ns=200_000_000 + k * 33_333_333, exposure_ns=10_000_000, skew_ns=25_000_000,
                               rows_full=96, row0=0, rows=96)
        sig = []
        for t0, t1 in shake.band_windows(ft, 8, true_offset):
            b = shake.path(g, t0, t1, 3000, 90)
            sig.append(b.rms_px)
        imgs.append(blur_rows(tex, sig) + rng.normal(0, 0.5, tex.shape))
        timing.append(ft)
    r = shake.estimate_offset(imgs, timing, g, 3000, 90, bands=8, search_ms=20, step_ms=0.5)
    assert r["r"] > 0.6
    assert r["offset_ns"] == pytest.approx(true_offset, abs=1.5e6)


def test_wiener_restores_a_known_blur():
    rng = np.random.default_rng(2)
    img = np.zeros((64, 64))
    img[:, 32:] = 100.0
    b = shake.path(gyro_const(wx=0.1), 50_000_000, 70_000_000, 3000, 90)
    k = shake.kernel(b)
    from numpy.fft import irfft2, rfft2
    K = np.zeros_like(img)
    K[: k.shape[0], : k.shape[1]] = k
    K = np.roll(K, (-(k.shape[0] // 2), -(k.shape[1] // 2)), axis=(0, 1))
    blurred = irfft2(rfft2(img) * rfft2(K), s=img.shape) + rng.normal(0, 0.2, img.shape)
    restored = shake.wiener(blurred, k, nsr=1e-3)
    edge = lambda a: np.abs(np.diff(a[20:44, 24:40], axis=1)).max()  # noqa: E731
    assert edge(restored) > 1.8 * edge(blurred)
