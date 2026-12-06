"""G-SHAKE judges: registration, the kernel-size fit on synthetic motion-blurred edges, and the pure judges."""
from __future__ import annotations

import math

import numpy as np

from holoscope import shake
from holoscope.gates import shake as gs
from holoscope.gates.sfr import esfr, width_10_90


def edge_image(h: int, w: int, angle_deg: float, sigma: float) -> np.ndarray:
    """A slanted step (10 -> 200) blurred by a Gaussian of sigma px, sampled at pixel centres."""
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float64)
    a = math.radians(angle_deg)
    d = (xx - w / 2) * math.cos(a) - (yy - h / 2) * math.sin(a)
    erf = np.vectorize(math.erf)
    return 10 + 190 * 0.5 * (1 + erf(d / (sigma * math.sqrt(2))))


def convolve(img: np.ndarray, k: np.ndarray) -> np.ndarray:
    pad = k.shape[0]
    p = np.pad(img, pad, mode="edge")
    K = np.zeros_like(p)
    K[:k.shape[0], :k.shape[1]] = k
    K = np.roll(K, (-(k.shape[0] // 2), -(k.shape[1] // 2)), axis=(0, 1))
    return np.fft.irfft2(np.fft.rfft2(p) * np.fft.rfft2(K), s=p.shape)[pad:-pad, pad:-pad]


def motion(rng: np.random.Generator, amp: float) -> shake.Blur:
    t = np.arange(0, 40_000_000, 2_000_000, dtype=np.int64)
    w = np.cumsum(rng.standard_normal((t.size, 3)), axis=0) * amp
    b = shake.path(shake.Gyro(t, w), 5_000_000, 15_000_000, 1000.0)
    assert b is not None
    return b


def test_phase_shift_and_cut_agree():
    rng = np.random.default_rng(1)
    ref = rng.standard_normal((96, 128)).cumsum(axis=1)
    img = np.roll(ref, (-3, 5), axis=(0, 1))   # img[y, x] = ref[y + 3, x - 5]
    sh = gs.phase_shift(ref, img)
    assert sh == (3, -5)
    roi = (20, 60, 30, 90)
    assert np.array_equal(gs.cut(img, roi, sh), ref[20:60, 30:90])


def test_edge_normal_matches_the_edge():
    for ang in (5.0, -7.0, 84.0):
        r = esfr(edge_image(96, 96, ang, 1.0))
        nu, nv = gs.edge_normal(r)
        a = math.radians(ang)
        assert abs(abs(nu * math.cos(a) - nv * math.sin(a)) - 1) < 0.01


def _fit_on_synthetic(shuffle: bool) -> dict:
    rng = np.random.default_rng(7)
    base = edge_image(128, 128, 5.0, 1.0)
    w, b = [], []
    blurs = [motion(rng, a) for a in np.linspace(0.02, 0.4, 24)]
    paired = list(blurs)
    if shuffle:
        rng.shuffle(paired)
    for bl, guess in zip(blurs, paired):
        img = convolve(base, shake.kernel(bl)) + rng.normal(0, 0.5, base.shape)
        r = esfr(img[16:-16, 16:-16])
        w.append(width_10_90(r))
        b.append(shake.width_along(guess, gs.edge_normal(r)))
    return gs.kernel_fit(np.array(w), np.array(b))


def test_kernel_fit_recovers_unit_size():
    fit = _fit_on_synthetic(shuffle=False)
    assert fit["r"] >= 0.9
    assert 0.7 <= fit["c"] <= 1.4      # the gate's c range [0.5, 2] brackets a kernel of the right size


def test_kernel_fit_negative_control_wrong_kernels():
    fit = _fit_on_synthetic(shuffle=True)
    assert not (fit["r"] >= 0.8 and 0.5 <= fit["c"] <= 2.0)


def test_wiener_with_true_kernel_sharpens():
    rng = np.random.default_rng(3)
    bl = motion(rng, 0.3)
    assert bl.rms_px > 1.5
    k = shake.kernel(bl)
    img = convolve(edge_image(128, 128, 5.0, 0.7), k) + rng.normal(0, 0.2, (128, 128))
    r0 = esfr(img[24:-24, 24:-24])
    r1 = esfr(shake.wiener(img, k, gs.WIENER_NSR)[24:-24, 24:-24])
    assert r1["mtf50"] > 1.15 * r0["mtf50"]
    assert gs.overshoot(r1) < 0.2


def test_lucky_judge():
    m = [0.1] * 20 + [0.2] * 10
    assert gs.lucky_judge(m, 25)["pass"]
    assert not gs.lucky_judge(m, 3)["pass"]
    flat = [0.1 + 0.0005 * i for i in range(30)]
    j = gs.lucky_judge(flat, 29)
    assert not j["exercised"] and not j["pass"]


def test_offsets_judge():
    good = [{"offset_ns": 4.0e6, "r": 0.7}, {"offset_ns": 5.5e6, "r": 0.8}, {"offset_ns": 4.5e6, "r": 0.65}]
    assert gs.offsets_judge(good, [60, 60, 60])["pass"]
    assert gs.offsets_judge(good, [60, 60, 60])["offset_ns"] == 4.5e6
    assert not gs.offsets_judge(good, [60, 59, 60])["pass"]
    spread = [dict(g) for g in good]
    spread[1]["offset_ns"] = 7.0e6
    assert not gs.offsets_judge(spread, [60, 60, 60])["pass"]


def test_spearman_and_flat_noise():
    assert gs.spearman(np.array([1, 2, 3, 4.0]), np.array([10, 20, 30, 45.0])) == 1.0
    assert gs.spearman(np.array([1, 2, 3, 4.0]), np.array([4, 3, 2, 1.0])) == -1.0
    yy, xx = np.mgrid[0:50, 0:50]
    rng = np.random.default_rng(0)
    n = rng.normal(0, 2.0, (50, 50))
    assert abs(gs.flat_noise(3 * yy + 0.5 * xx + 100 + n) - n.std()) < 0.05


def test_half_grey():
    raw = np.array([[10, 20], [30, 40]], dtype=np.uint16)
    assert gs.half_grey(raw, (5, 5, 5, 5))[0, 0] == 20.0


def test_report_number_null_is_nan():
    """The app writes a NaN focal length as null (issue #87); the gate reads it back as NaN, as it did an absent one."""
    assert math.isnan(gs._num(None))
    assert gs._num(3456.5) == 3456.5
    assert gs._num(3) == 3.0