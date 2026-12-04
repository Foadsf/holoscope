"""Capture engine raw path: DNG bytes (core vs twin), LibRaw readability, photon transfer and merge parity."""
from __future__ import annotations

import os

import numpy as np
import pytest

from holoscope import dng, rawmerge as rm

try:
    from holoscope import rawnative

    rawnative.lib()
    HAVE_NATIVE = True
except Exception:  # noqa: BLE001 - any load failure means "no native library here"
    HAVE_NATIVE = False

needs_native = pytest.mark.skipif(not HAVE_NATIVE and os.environ.get("HOLOSCOPE_REQUIRE_NATIVE") != "1",
                                  reason="holoscope native library not built")

W, H, WHITE, BLACK = 192, 128, 1023, 64.0
SHOT100, READ100 = 0.5, 4.0


def scene(x, y):
    return 120 + 80 * np.sin(x * 0.11) * np.cos(y * 0.07) + np.where(x + 0.4 * y > 110, 220, 0)


def shoot(rng, gain=1.0, sx=0, sy=0):
    yy, xx = np.mgrid[0:H, 0:W]
    m = scene(xx + sx, yy + sy) * gain
    r = np.floor(BLACK + m + np.sqrt(SHOT100 * m + READ100) * rng.standard_normal((H, W)) + 0.5)
    return np.clip(r, 0, WHITE).astype(np.uint16)


def truth_model():
    return rm.NoiseModel(SHOT100 / 100, READ100 / 1e4, 0.0)


def meta(w=W, h=H, **kw):
    m = dng.DngMeta(width=w, height=h, cfa=1, black=(64.0, 64.5, 63.0, 64.0), white=1023, make="unit", model="test",
                    color_matrix1=(0.6748046875, -0.0888671875, -0.1123046875, -0.50390625, 1.40625, 0.0673828125,
                                   -0.2197265625, 0.4951171875, 0.4833984375),
                    as_shot_neutral=(0.5, 1.0, 0.6), orientation=6, exposure_s=0.01, fnumber=1.7, focal_mm=4.3,
                    iso=100, noise_profile=(1e-4, 1e-6, 1e-4, 1e-6, 1e-4, 1e-6), has_forward=True,
                    forward_matrix1=(0.7, 0.02, 0.22, 0.26, 0.74, 0.0, 0.04, -0.57, 1.35),
                    forward_matrix2=(0.6, 0.09, 0.27, 0.15, 0.84, 0.01, -0.06, -0.9, 1.79),
                    datetime="2026:12:04 12:00:00", software="holoscope test", description='{"k": 1}')
    for k, v in kw.items():
        setattr(m, k, v)
    return m


def test_dng_round_trip():
    px = (np.arange(W * H) % 1024).astype(np.uint16).reshape(H, W)
    tags, img = dng.read(dng.encode(px, meta()))
    assert np.array_equal(img, px)
    assert tags[33422] == (1, 0, 2, 1)          # GRBG
    assert tags[50717] == (1023,)
    assert tags[50714] == pytest.approx((64.0, 64.5, 63.0, 64.0))
    assert tags[274] == (6,)
    assert tags[50728] == pytest.approx((0.5, 1.0, 0.6), abs=1e-6)
    assert tags[33434] == pytest.approx((0.01,))


@needs_native
def test_dng_core_and_twin_bytes_identical():
    rng = np.random.default_rng(1)
    px = rng.integers(0, 1024, size=(H, W), dtype=np.uint16)
    for cfa in range(4):
        m = meta(cfa=cfa)
        assert rawnative.dng_encode(px, m) == dng.encode(px, m)
    m = meta(has_matrix2=False, has_forward=False, noise_profile=(), description="")
    assert rawnative.dng_encode(px, m) == dng.encode(px, m)


@needs_native
def test_dng_negative_control_one_field():
    px = np.zeros((H, W), dtype=np.uint16)
    assert rawnative.dng_encode(px, meta()) != dng.encode(px, meta(white=1022))


def test_dng_opens_in_libraw(tmp_path):
    rawpy = pytest.importorskip("rawpy")
    rng = np.random.default_rng(2)
    px = (64 + rng.integers(0, 900, size=(H, W))).astype(np.uint16)
    p = tmp_path / "t.dng"
    dng.write(p, px, meta())
    with rawpy.imread(str(p)) as r:
        assert r.raw_image.shape == (H, W)
        assert np.array_equal(r.raw_image, px)
        assert "".join(chr(r.color_desc[c]) for c in r.raw_pattern.ravel()) in ("GRBG",)
        assert r.white_level == 1023
        assert list(r.black_level_per_channel) == [64, 64, 63, 64] or list(r.black_level_per_channel) == [64, 65, 63, 64]


def test_twin_merge_gain_and_alignment():
    rng = np.random.default_rng(3)
    shifts = [(0, 0), (0, 0), (6, -4), (0, 0), (-4, 2), (0, 0), (0, 0), (0, 0)]
    frames = [rm.RawFrame(shoot(rng, 1.0, *s), (BLACK,) * 4, 0.01, 100) for s in shifts]
    out, clip, st = rm.merge_raw(frames, WHITE, truth_model())
    yy, xx = np.mgrid[0:H, 0:W]
    inner = np.s_[16:-16, 16:-16]
    e1 = np.sqrt(((frames[0].data - BLACK - scene(xx, yy))[inner] ** 2).mean())
    en = np.sqrt(((out - scene(xx, yy))[inner] ** 2).mean())
    assert e1 / en >= 0.9 * np.sqrt(8)
    assert (2 * st.global_dx[2], 2 * st.global_dy[2]) == (-6, 4)
    assert (2 * st.global_dx[4], 2 * st.global_dy[4]) == (4, -2)
    assert not clip.any()


def test_twin_merge_negative_control_without_alignment():
    rng = np.random.default_rng(3)
    shifts = [(0, 0), (0, 0), (6, -4), (0, 0), (-4, 2), (0, 0), (0, 0), (0, 0)]
    frames = [rm.RawFrame(shoot(rng, 1.0, *s), (BLACK,) * 4, 0.01, 100) for s in shifts]
    _, _, st = rm.merge_raw(frames, WHITE, truth_model(), rm.MergeParams(align=False))
    assert st.global_dx[2] == 0  # nothing aligned, so the shifted frames are rejected
    assert st.rejected_fraction > 0.1


@needs_native
def test_merge_core_matches_twin():
    rng = np.random.default_rng(4)
    shifts = [(0, 0), (2, 0), (6, -4), (0, 0), (-4, 2), (0, 2)]
    frames = [rm.RawFrame(shoot(rng, 1.0, *s), (BLACK, BLACK + 1, BLACK - 1, BLACK), 0.01, 100) for s in shifts]
    frames[3].data[40:60, 60:90] = 900  # a ghost
    nm = truth_model()
    tw, tclip, tst = rm.merge_raw(frames, WHITE, nm, rm.MergeParams(ref=1))
    with rawnative.Burst(W, H, WHITE) as b:
        for f in frames:
            b.add(f.data, f.black, f.exposure_s, f.iso)
        core, cst = b.merge(list(range(len(frames))), 1, nm)
    assert [tuple(o) for o in cst["offsets_raw"]] == [(2 * dx, 2 * dy) for dx, dy in zip(tst.global_dx, tst.global_dy)]
    d = np.abs(core.astype(np.float64) - tw)
    assert np.quantile(d, 0.9999) < 1e-2 and d.max() < 5.0
    assert cst["rejected_fraction"] == pytest.approx(tst.rejected_fraction, abs=1e-3)


@needs_native
def test_hdr_core_matches_twin():
    rng = np.random.default_rng(5)
    frames = [rm.RawFrame(shoot(rng, g), (BLACK,) * 4, t, 100) for g, t in ((0.625, 0.0025), (2.5, 0.01), (10, 0.04))]
    nm = truth_model()
    tw, tclip, _ = rm.merge_raw(frames, WHITE, nm, rm.MergeParams(ref=1))
    with rawnative.Burst(W, H, WHITE) as b:
        for f in frames:
            b.add(f.data, f.black, f.exposure_s, f.iso)
        core, cst = b.merge([0, 1, 2], 1, nm)
    assert (frames[1].data >= WHITE - 2).sum() > 500
    assert cst["clipped_out"] == int(tclip.sum()) == 0
    assert np.quantile(np.abs(core - tw), 0.9999) < 1e-2


@needs_native
def test_ptc_core_matches_twin():
    rng = np.random.default_rng(6)
    a, b_ = shoot(rng, 1.5), shoot(rng, 1.5)
    tm, tv = rm.ptc_pair(rm.RawFrame(a, (BLACK,) * 4), rm.RawFrame(b_, (BLACK,) * 4), WHITE, 16)
    with rawnative.Burst(W, H, WHITE) as b:
        b.add(a, (BLACK,) * 4, 0.01, 100)
        b.add(b_, (BLACK,) * 4, 0.01, 100)
        cm, cv = b.ptc(0, 1, 16)
    assert np.allclose(cm, tm, rtol=1e-9) and np.allclose(cv, tv, rtol=1e-9)
    fc, ft = rawnative.fit_ptc(cm, cv, 12), rm.fit_ptc(tm, tv, 12)
    assert fc["slope"] == pytest.approx(ft["slope"], rel=1e-9) and fc["bins"] == ft["bins"]
