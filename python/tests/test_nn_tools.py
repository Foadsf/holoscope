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


def _grain_pairs(model_fn, n_pairs=4, size=160, sigma=4.0, seed=3):
    """Reference: grain through a Gaussian MTF (31 um pixels); baseline: reference + noise; model: model_fn(baseline)."""
    rng = np.random.default_rng(seed)
    pitch = 0.031
    f = np.hypot(np.fft.fftfreq(size)[:, None], np.fft.fftfreq(size)[None, :]) / pitch
    mtf = np.exp(-(f / 14.0) ** 2)
    g = hal.grain_field(size, 31.0, 46.0, seed=11) * 12.0
    ref = 700.0 + np.real(np.fft.ifft2(np.fft.fft2(g) * mtf))
    pairs = []
    for _ in range(n_pairs):
        ba, bb = (ref + rng.normal(0, sigma, ref.shape) for _ in range(2))
        pairs.append((ba, bb, model_fn(ba), model_fn(bb), ref))
    return pairs, pitch


def _filter(x, gain_of_f):
    size = x.shape[0]
    f = np.hypot(np.fft.fftfreq(size)[:, None], np.fft.fftfreq(size)[None, :]) / 0.031
    return x.mean() + np.real(np.fft.ifft2(np.fft.fft2(x - x.mean()) * gain_of_f(f)))


def test_grain_check_passes_a_faithful_model_and_fails_smoothing_and_sharpening():
    pairs, pitch = _grain_pairs(lambda x: x)
    ok = hal.grain_check(pairs, pitch, sr=False)
    assert ok["pass"], ok
    assert all(0.9 < r < 1.1 for r in ok["model"]["ratios"])
    smooth, _ = _grain_pairs(lambda x: _filter(x, lambda f: np.exp(-(f / 6.0) ** 2)))
    assert not hal.grain_check(smooth, pitch, sr=False)["pass"]
    sharp, _ = _grain_pairs(lambda x: _filter(x, lambda f: 1 + 1.5 * (1 - np.exp(-(f / 6.0) ** 2))))
    assert not hal.grain_check(sharp, pitch, sr=False)["pass"]


def test_grain_field_is_textured_and_non_gaussian():
    t = hal.grain_field(256, 31.0 / 8, 46.0)
    assert abs(t.mean()) < 1e-9 and abs(t.std() - 1) < 1e-9
    k = float(np.mean(t ** 4) - 3)
    assert k > 0.5  # fibre-like heavy tail, so sharpening and smoothing both move the kurtosis


def test_grain_check_fails_power_preserving_hardening():
    """Grain turned into sharper structure with its band powers nearly unchanged: only the kurtosis can catch it."""
    def harden(x):
        d = x - x.mean()
        y = np.sign(d) * np.abs(d) ** 1.2
        return x.mean() + y * d.std() / y.std()
    pairs, pitch = _grain_pairs(harden)
    r = hal.grain_check(pairs, pitch, sr=False)
    assert all(r["band_pass"]) and not r["kurtosis_pass"] and not r["pass"], r


def _render_truth(sc_fn, size=32):
    from holoscope.nn import simraw
    cam = simraw.Camera()
    with hal.fine(8):
        n = (size + 16) * simraw.FINE
        sc = sc_fn(n, cam.object_pixel_um / simraw.FINE)
        b = simraw.make_burst(np.random.default_rng(0), size, 2, cam, simraw.Noise(a=0.4, b=4.0), scene=sc,
                              motion_px=0.8, level_dn=500.0, defocus_px=0.0)
    return b.clean_raw[4:-4, 4:-4].astype(np.float64)


@pytest.mark.parametrize("f", [60.0, 80.0])
def test_beyond_cutoff_grating_truth_is_blank_and_a_rasterised_square_wave_is_not(f):
    # HAL-1 (b) target: beyond the 46 lp/mm cutoff the optics pass nothing, so the noise-free truth must be flat.
    assert _render_truth(lambda n, um: hal.scene("grating", n, um, f)).std() < 0.1
    # Negative control: the run-1 target (a square wave rasterised on the render grid) folds harmonics into the
    # passband and is not blank.
    def square(n, um):
        xx = (np.arange(n) - n / 2)[None, :].repeat(n, 0)
        period = 1000.0 / f / um
        return np.repeat(np.where(np.mod(xx, period) < period / 2, 0.08, 0.85).astype(np.float32)[..., None], 3, 2)
    assert _render_truth(square).std() > 5.0


def test_band_limited_grating_keeps_the_low_frequency_bars():
    xx = np.arange(4096, dtype=np.float64)[None, :]
    g = hal.grating(xx, 31.0 / 8, 10.0, 0.85, 0.08)[0]
    period = 1000.0 / 10.0 / (31.0 / 8)
    sq = np.where(np.mod(xx[0], period) < period / 2, 0.08, 0.85)
    assert abs(g.mean() - sq.mean()) < 0.01 and np.corrcoef(g, sq)[0, 1] > 0.97


def test_beyond_cutoff_ratio_flags_an_alias_grating_and_passes_noise():
    rng = np.random.default_rng(5)
    flat = np.median([hal.power(rng.normal(0, 1, (128, 128))) for _ in range(5)], axis=0)
    pitch = 0.031
    fa = (60.0 * pitch) % 1.0
    fa = min(fa, 1 - fa)  # 60 lp/mm folded on a 31 um grid: 0.14 cycles per pixel
    # The gate averages the spectra of its 16 repetitions; a single periodogram's bins are exponential and would
    # exceed 3x the median by chance.
    blank = np.mean([hal.power(rng.normal(0, 1, (128, 128))) for _ in range(16)], axis=0)
    assert hal.beyond_cutoff_ratio(blank, flat, 60.0, (pitch,), pitch) <= 3.0
    x = np.arange(128)[None, :]
    alias = np.mean([hal.power(rng.normal(0, 1, (128, 128)) + 0.5 * np.cos(2 * np.pi * fa * x + rng.uniform(0, 6)))
                     for _ in range(16)], axis=0)
    assert hal.beyond_cutoff_ratio(alias, flat, 60.0, (pitch,), pitch) > 3.0


def test_paired_bursts_share_motion_and_differ_only_in_noise():
    from holoscope.nn import simraw
    rng = np.random.default_rng(2)
    cam, nz = simraw.Camera(), simraw.Noise(a=0.4, b=4.0)
    with hal.fine(4):
        sc = hal.scene("bars", (32 + 16) * 4, cam.object_pixel_um / 4)
        kw = dict(motion_px=0.8, level_dn=500.0, defocus_px=0.0, scene=sc)
        a = simraw.make_burst(rng, 32, 4, cam, nz, **kw)
        b = simraw.make_burst(rng, 32, 4, cam, nz, shifts=a.shifts, **kw)
        c = simraw.make_burst(rng, 32, 4, cam, nz, **kw)
    assert np.array_equal(a.shifts, b.shifts) and np.array_equal(a.clean_raw, b.clean_raw)
    d_pair = (a.raw[1:].astype(np.float64) - b.raw[1:]).std()
    d_indep = (a.raw[1:].astype(np.float64) - c.raw[1:]).std()
    sigma = np.sqrt(0.4 * 500.0 + 4.0)
    assert 0.8 * np.sqrt(2) * sigma < d_pair < 1.3 * np.sqrt(2) * sigma  # noise only
    assert d_indep > 1.5 * d_pair  # independent motion adds texture differences (the run-1 bias)


def test_line_coverage_is_anti_aliased_and_keeps_the_width():
    from holoscope.nn import simraw
    u = np.arange(-50, 50, dtype=np.float64)
    for lo, w in ((0.3, 1.29), (-7.6, 2.58), (10.0, 0.4)):  # 0.01 / 0.02 mm lines on a 7.75 um grid, a sub-pixel one
        cov = simraw._coverage(u, lo, lo + w)
        assert abs(cov.sum() - w) < 1e-9 and cov.max() <= 1.0 and ((cov > 0) & (cov < 1)).any()


def test_training_never_draws_the_hal_grain_seed():
    from holoscope.nn import simraw

    class Fixed:
        def integers(self, *a, **k):
            return simraw.HAL_GRAIN_SEED
    assert simraw._training_grain_seed(Fixed()) != simraw.HAL_GRAIN_SEED


def test_gratings_beyond_the_render_grid_nyquist_are_blank():
    from holoscope.nn import simraw
    u = np.arange(2048, dtype=np.float64)
    g = simraw.band_limited_square(u, 31.0 / 4, 70.0, 0.85, 0.08)  # 70 lp/mm > 64.5 lp/mm Nyquist of a 7.75 um grid
    assert np.ptp(g) < 1e-6 and abs(g.mean() - (0.85 + 0.08) / 2) < 1e-6


def test_card_scenes_carry_grain_and_kinds_are_reported():
    from holoscope.nn import simraw
    rng = np.random.default_rng(3)
    kinds = set()
    for _ in range(40):
        sc, k = simraw.random_scene_kind(rng, 128, 31.0 / 4)
        assert sc.shape == (128, 128, 3) and 0 <= sc.min() and sc.max() <= 1
        kinds.add(k)
    assert kinds == set(simraw.SCENE_KINDS)
    paper = simraw.blank_paper(np.random.default_rng(1), 256, 31.0 / 4)[..., 0]
    assert paper.std() / paper.mean() > 0.001
