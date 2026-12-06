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
        assert list(r.black_level_per_channel) in ([64, 64, 63, 64], [64, 65, 63, 64])  # 64.5 rounds either way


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
    # the same integer definition: the same bits (core/include/holoscope/raw_merge_plan.hpp)
    assert np.array_equal(core.astype(np.float64), tw)
    assert cst["rejected_fraction"] == tst.rejected_fraction and cst["mean_weight"] == tst.mean_weight
    assert cst["clipped_out"] == tst.clipped_out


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
    assert np.array_equal(core.astype(np.float64), tw)


def glare_bracket(rng):
    """3 exposures 2 EV apart of a textured scene with a glare peak: clipped over a wide disc in the middle and long
    frames, and only at its core in the short one."""
    yy, xx = np.mgrid[0:H, 0:W]
    m = 150 + 120 * ((xx // 3 + yy // 2) % 2) + 6000 * np.exp(-((xx - 96) ** 2 + (yy - 64) ** 2) / (2 * 22.0 ** 2))
    out = []
    for g, t in ((0.25, 0.0025), (1.0, 0.01), (4.0, 0.04)):
        mm = m * g
        r = np.floor(BLACK + mm + np.sqrt(SHOT100 * mm + READ100) * rng.standard_normal((H, W)) + 0.5)
        out.append(rm.RawFrame(np.clip(r, 0, WHITE).astype(np.uint16), (BLACK,) * 4, t, 100))
    return out


def unclipped_input_clipped_output(frames, merged):
    any_unclipped = np.zeros(merged.shape, dtype=bool)
    for f in frames:
        any_unclipped |= f.data < WHITE - 2
    return int(((merged >= (WHITE - 2 - BLACK) / 0.25 - 1e-6) & any_unclipped).sum())


def short_only_wrong(frames, merged):
    """Samples where only the short frame is unclipped: the merge must return that very sample over its gain."""
    only = (frames[0].data < WHITE - 2) & (frames[1].data >= WHITE - 2) & (frames[2].data >= WHITE - 2)
    want = (frames[0].data.astype(np.float64) - BLACK) / 0.25
    return int(only.sum()), int((only & (np.abs(merged - want) > 1e-3)).sum())


def test_hdr_glare_keeps_unclipped_short_samples():
    # the middle frame is clipped and flat over the glare: its tiles carry no position and must not pull the short
    # frame's samples (clipped ones near the core) from elsewhere (G-HDR-1: no clipped output where an input was unclipped)
    frames = glare_bracket(np.random.default_rng(7))
    clipped_mid, clipped_short = (frames[1].data >= WHITE - 2).sum(), (frames[0].data >= WHITE - 2).sum()
    assert clipped_mid > 2000 and 0 < clipped_short < clipped_mid / 4
    tw, _, _ = rm.merge_raw(frames, WHITE, truth_model(), rm.MergeParams(ref=1))
    n_only, wrong = short_only_wrong(frames, tw)
    assert n_only > 1000 and wrong == 0
    assert unclipped_input_clipped_output(frames, tw) == 0
    if HAVE_NATIVE:
        with rawnative.Burst(W, H, WHITE) as b:
            for f in frames:
                b.add(f.data, f.black, f.exposure_s, f.iso)
            core, _ = b.merge([0, 1, 2], 1, truth_model())
        assert short_only_wrong(frames, core)[1] == 0
        assert unclipped_input_clipped_output(frames, core) == 0
        assert np.array_equal(core.astype(np.float64), tw)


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


def _two_frames(f0, f1, black=0.0):
    return [rm.RawFrame(f0, (black,) * 4, 0.064, 100), rm.RawFrame(f1, (black,) * 4, 0.001, 100)]


def test_twin_merge_weight_past_2_64():
    """Issue #80 (1): a black reference and a -6 EV outlier, white 65535: weight 0 everywhere, the reference's 0 out.
    16 S^2 wrapped to 0 in uint64 and gave full weight to 9 quads."""
    f1 = np.full((32, 32), 29127, dtype=np.uint16)
    f1[16:18, 16:18] = 29128
    out, _, st = rm.merge_raw(_two_frames(np.zeros((32, 32), np.uint16), f1), 65535, rm.NoiseModel(0.01, 0.0, 1.0),
                              rm.MergeParams(align=False))
    assert st.mean_weight == 0.0
    assert out[16, 16] == 0.0


def test_twin_merge_sample_far_below_black():
    """Issue #80 (2): black 1025, the reference clipped at (16, 16), a -6 EV frame of 0 DN there: -65600 DN. The
    fixed bias of 2^20 wrapped."""
    f0 = np.full((32, 32), 1025, dtype=np.uint16)
    f0[16, 16] = 16383
    out, _, _ = rm.merge_raw(_two_frames(f0, np.zeros((32, 32), np.uint16), 1025.0), 16383,
                             rm.NoiseModel(1e4, 1e6, 1e10), rm.MergeParams(align=False))
    assert out[16, 16] == -65600.0


def test_twin_weight_graded_past_2_64():
    """Issue #80: 2^18 S^2 past 2^64 in the graded range: 640 - floor(512 |S| / sqrt(n V16)), exactly."""
    S = 9 * (1046528 - 64000)
    V16 = round(S * S / 9 / 64000) * 64000  # as core/tests/test_raw.cpp (4); the 64-bit search gave 256 here
    m = max(384, min(639, int(np.floor(512 * S / np.sqrt(9.0 * V16)))))
    got = rm._weight_q8(np.array([S]), np.array([9]), np.array([V16]))[0]
    assert abs(int(got) - (640 - m)) <= 1 and got not in (0, 256)


@needs_native
def test_dng_non_ascii_strings_are_utf8_in_core_and_twin():
    """Issue #101: the twin wrote DNG strings as Latin-1 and its native call raised on characters outside it, while the
    app hands the core UTF-8 (JNI). Both now write UTF-8."""
    rng = np.random.default_rng(2)
    px = rng.integers(0, 1024, size=(H, W), dtype=np.uint16)
    m = meta(description="5 µm — Ω \U0001f52c", model="tést")
    b = dng.encode(px, m)
    assert rawnative.dng_encode(px, m) == b
    assert "5 µm — Ω \U0001f52c".encode() + b"\0" in b
    tags, _ = dng.read(b)
    assert tags[272] == "tést"
