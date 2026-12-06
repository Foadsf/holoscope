"""Multi-view at micro scale (G-TOPO-TWIN-2, twin only): the core's ported plane sweep with exact poses, the ported
pose stage end to end on a rendered handheld burst, and a negative control (a wrong baseline must fail the gate)."""
import os
import warnings

import numpy as np
import pytest

from holoscope.topo import mv

try:
    from holoscope import native

    native.lib()
    HAVE_NATIVE = True
except Exception:  # noqa: BLE001
    HAVE_NATIVE = False

needs_native = pytest.mark.skipif(not HAVE_NATIVE and os.environ.get("HOLOSCOPE_REQUIRE_NATIVE") != "1",
                                  reason="native library not built")


def test_look_at_is_a_rotation():
    R = mv.look_at(np.array([0.01, 0.003, 0.1]), np.zeros(3))
    assert np.allclose(R @ R.T, np.eye(3)) and np.isclose(np.linalg.det(R), 1.0)
    assert np.allclose(R[:, 2], -np.array([0.01, 0.003, 0.1]) / np.linalg.norm([0.01, 0.003, 0.1]))


@needs_native
def test_exact_poses_recover_both_steps():
    r = mv.twin_mv(seed=0, rot_noise_deg=0.0, pos_noise_m=0.0)
    assert r["source"] == "twin"
    for s in r["steps"]:
        assert s["evaluable"] and s["pass"], s


@needs_native
def test_negative_control_wrong_baseline_fails():
    """Poses scaled by 0.8 (a 20 % baseline error) must fail the 0.5 mm step."""
    orig = mv.mv_depth

    def scaled(views, ref, srcs, *a, **k):
        c = views[ref].C
        return orig([mv.View(v.image, v.K, v.R, c + 0.8 * (v.C - c)) for v in views], ref, srcs, *a, **k)

    mv.mv_depth = scaled
    try:
        r = mv.twin_mv(seed=0, rot_noise_deg=0.0, pos_noise_m=0.0)
    finally:
        mv.mv_depth = orig
    assert not r["pass"]


@needs_native
def test_g_topo_twin_2_burst_end_to_end():
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        r = mv.twin_mv_burst(seed=1)
    assert r["pose"]["rms_px"] < 0.2 and r["pose"]["tracks"] > 100
    assert r["pass"], r["steps"]


def _gate_scene(blade=True, gap=(0.0, 0.2e-3), kink=0.0, seed=0):
    """A height map on a 40 µm grid around the blade: a bowed card, and a rigid blade standing off it."""
    rng = np.random.default_rng(seed)
    x0, x1, y0, y1 = mv.BLADE_FOOTPRINT
    xs = np.arange(x0 - 0.006, x1 + 0.006, 40e-6)
    ys = np.arange(y0 - 0.006, y1 + 0.006, 40e-6)
    Xt, Yt = np.meshgrid(xs, ys)
    card = 0.25e-3 - 0.2 * Xt ** 2 + 3e-6 * rng.standard_normal(Xt.shape)
    on = (Xt >= x0) & (Xt < x1) & (Yt >= y0) & (Yt < y1)
    hgt = card.copy()
    if blade:
        g = gap[0] + (gap[1] - gap[0]) * (Xt - x0) / (x1 - x0) + kink * (Xt > (x0 + x1) / 2)
        hgt[on] = (0.25e-3 - 0.2 * Xt ** 2 + 0.1e-3 + g + 3e-6 * rng.standard_normal(Xt.shape))[on]
    return hgt, np.ones_like(hgt, bool), Xt, Yt, ~on


def test_blade_gate_lower_bound_planarity_gap_line():
    T = 0.038e-3
    g = mv.blade_gate(*_gate_scene(), T)
    assert g["pass"] and g["evaluable"], g["step_mm"]
    x0, x1 = mv.BLADE_FOOTPRINT[:2]
    expect = 0.2 * (np.array(g["segment_centre_mm"]) * 1e-3 - x0) / (x1 - x0)  # mm, at each segment centre
    assert np.allclose(g["gap_mm"], expect, atol=0.01)  # the gap is reported, not scored
    assert not mv.blade_gate(*_gate_scene(blade=False), T)["lower_bound_pass"]  # negative control: no blade
    # A non-rigid top, a kink mid-blade: the quadratic absorbs part of it, so (b) and (c) only see kinks of several T.
    # Measured power: a 0.15 mm (4 T) kink passes both (RMS 0.037 and 0.021 mm); 0.3 mm (8 T) must fail.
    kinked = mv.blade_gate(*_gate_scene(kink=0.3e-3), T)
    assert not (kinked["planarity_pass"] and kinked["gap_line_pass"])


def _poses_rc(h: int, K: list[float], n: int = 3, w: int = 16) -> int:
    import ctypes as C

    L = mv._lib_poses()
    imgs = [np.full((h, w), 128, np.uint8) for _ in range(n)]
    ptrs = (C.c_void_p * n)(*[im.ctypes.data for im in imgs])
    t = np.arange(n, dtype=np.int64) * 33_000_000
    ex, sk = np.full(n, 0.01), np.full(n, 0.02)
    tg = np.arange(20, dtype=np.int64) * 5_000_000
    g3, a3 = np.zeros((20, 3)), np.tile([0.0, 0.0, 9.81], (20, 1))
    K4 = np.asarray(K, np.float64)
    R9, C3, info = np.zeros(9 * n), np.zeros(3 * n), np.zeros(16)
    return L.hsp_mv_poses(w, h, n, ptrs, t.ctypes.data, ex.ctypes.data, sk.ctypes.data, 20, tg.ctypes.data,
                          g3.ctypes.data, 20, tg.ctypes.data, a3.ctypes.data, K4.ctypes.data, 0, R9.ctypes.data,
                          C3.ctypes.data, info.ctypes.data)


def _depth_rc(K_src: list[float], h: int = 16, w: int = 16) -> int:
    import ctypes as C

    L = mv._lib()
    rng = np.random.default_rng(0)
    imgs = [rng.integers(0, 256, (h, w), dtype=np.uint8) for _ in range(2)]
    ptrs = (C.c_void_p * 2)(*[im.ctypes.data for im in imgs])
    K4 = np.asarray([20.0, 20.0, w / 2, h / 2] + list(K_src), np.float64)
    R9 = np.tile(np.eye(3).ravel(), 2)
    C3 = np.asarray([0.0, 0.0, 0.0, 0.001, 0.0, 0.0])
    src = np.asarray([1], np.int32)
    out = np.zeros(h * w, np.float32)
    return L.hsp_mv_depth(w, h, 2, ptrs, K4.ctypes.data, R9.ctypes.data, C3.ctypes.data, 0, src.ctypes.data, 1, 0.09,
                          0.13, 8, 1, 0, out.ctypes.data)


@needs_native
def test_mv_abi_rejects_degenerate_intrinsics():
    """fx <= 0 made the tracker's rotation prediction NaN, which looped forever on x86, and h = 1 divides the row time
    by zero (issue #90): both are argument errors (HSP_ERR_ARG = -1) now. Valid arguments still get past the check
    (blank frames then fail inside the pose stage, with another code)."""
    assert _poses_rc(16, [100.0, 100.0, 8.0, 8.0]) not in (-1, 0)
    assert _poses_rc(16, [0.0, 100.0, 8.0, 8.0]) == -1
    assert _poses_rc(16, [100.0, -1.0, 8.0, 8.0]) == -1
    assert _poses_rc(16, [100.0, 100.0, float("nan"), 8.0]) == -1
    assert _poses_rc(1, [100.0, 100.0, 8.0, 0.0]) == -1
    assert _depth_rc([20.0, 20.0, 8.0, 8.0]) >= 0
    assert _depth_rc([0.0, 20.0, 8.0, 8.0]) == -1
    assert _depth_rc([20.0, float("inf"), 8.0, 8.0]) == -1