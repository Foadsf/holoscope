"""Depth from focus: the core (C ABI) against the numpy reference twin, and G-TOPO-TWIN-1 on rendered stacks.

Twin results test the code only; they are never phone measurements. CI sets HOLOSCOPE_REQUIRE_NATIVE=1 so a missing
native library fails instead of skipping.
"""
import os

import numpy as np
import pytest

from holoscope.topo import dff as D
from holoscope.topo import gates, surface, synth

try:
    from holoscope import native

    native.lib()
    HAVE_NATIVE = True
except Exception:  # noqa: BLE001
    HAVE_NATIVE = False

needs_native = pytest.mark.skipif(not HAVE_NATIVE and os.environ.get("HOLOSCOPE_REQUIRE_NATIVE") != "1",
                                  reason="native library not built")


def small_stack(seed=0, h=96, w=128, n=14):
    cam = synth.ThinLensCamera()
    sc = synth.step_scene(h=h, w=w, cam=cam, seed=seed)
    d = 1.0 / sc.z_m
    dof = cam.dof_d(float(np.median(d)))
    focus = np.linspace(d.min() - dof, d.max() + dof, n)
    slices, _ = synth.render_stack(sc.z_m, sc.albedo, focus, cam, np.random.default_rng(seed + 7))
    return sc, focus, slices, D.breathing_scale(focus, cam.f_m), dof


def test_warp_identity_and_shift():
    a = np.arange(48, dtype=np.uint8).reshape(6, 8)
    assert np.array_equal(D.warp(a, 1.0), a)
    assert np.array_equal(D.warp_nearest(a, 1.0), a)
    s = D.warp(a, 1.0, tx=1.0)  # whole-pixel shift: exact, clamped at the right border
    assert np.array_equal(s[:, :-1], a[:, 1:]) and np.array_equal(s[:, -1], a[:, -1])


def test_breathing_scale_thin_lens():
    s = D.breathing_scale([9.0, 9.5, 10.0], 4.3e-3, ref=1)
    v = 1.0 / (1.0 / 4.3e-3 - np.array([9.0, 9.5, 10.0]))
    assert np.allclose(s, v / v[1]) and s[1] == 1.0 and s[2] > 1.0 > s[0]


def test_window_half():
    assert D.window_half(np.arange(10) * 0.06, 0.49) == 7
    assert D.window_half(np.arange(10) * 0.5, 0.49) == 1
    assert D.window_half(np.arange(10) * 0.01, 0.49) == 8


@needs_native
def test_native_matches_reference():
    _, focus, slices, scale, dof = small_stack()
    p = D.DffParams(fit_half=D.window_half(focus, dof))
    a = D.run_native(slices, focus, scale=scale, params=p)
    b = D.run_reference(slices, focus, scale=scale, params=p)
    assert np.array_equal(a.aif, b.aif)
    assert np.array_equal(a.index, b.index)
    assert np.array_equal(a.peak, b.peak)
    assert a.noise_floor == b.noise_floor
    assert np.array_equal(a.flags, b.flags)
    v = a.valid
    assert v.sum() > 0.5 * v.size
    assert np.allclose(a.depth_d[v], b.depth_d[v], rtol=0, atol=1e-6)
    assert np.allclose(a.sigma_d[v], b.sigma_d[v], rtol=1e-5, atol=1e-9)


@needs_native
def test_native_refuses_bad_order():
    _, focus, slices, scale, _ = small_stack(n=6)
    f = np.array(focus)
    f[3] = f[1]  # not monotonic
    with pytest.raises(ValueError):
        D.run_native(slices, f, scale=scale)


@needs_native
def test_native_threads_bit_identical():
    _, focus, slices, scale, dof = small_stack()
    p = D.DffParams(fit_half=D.window_half(focus, dof))
    native.set_threads(1)
    a = D.run_native(slices, focus, scale=scale, params=p)
    for t in (2, 4, 8):
        native.set_threads(t)
        b = D.run_native(slices, focus, scale=scale, params=p)
        assert a.depth_d.tobytes() == b.depth_d.tobytes() and np.array_equal(a.aif, b.aif)


@needs_native
def test_native_image_size():
    """The size a handle reads each slice as: the Android JNI bridge bounds-checks slice arrays against it."""
    import ctypes as C

    L = D._lib()
    h = L.hsp_dff_create(13, 7, 4, 6, 2, 4, 1.0 / 3, 0.03, 1.10, 6.0)
    assert h
    try:
        w, hh = C.c_int(0), C.c_int(0)
        assert L.hsp_dff_image_size(h, C.byref(w), C.byref(hh)) == 0
        assert (w.value, hh.value) == (13, 7)
        assert L.hsp_dff_image_size(h, None, C.byref(hh)) == -1
        assert L.hsp_dff_image_size(None, C.byref(w), C.byref(hh)) == -1
    finally:
        L.hsp_dff_free(h)


@needs_native
def test_g_topo_twin_1():
    r = gates.twin_dff(seed=0)
    assert r["source"] == "twin" and r["sim3d_twin"] is True
    for s in r["steps"]:
        assert s["pass"], s
    assert r["flat_pass"] and r["reported_pass"] and r["sigma_pass"], r
    assert r["blank_reported"] == 0
    assert r["aif"]["pass"]
    assert r["pass"]


def test_negative_control_wrong_focus_fails_the_gate():
    """The reference estimator fed reversed focus distances must fail the twin step check (the gate can fail)."""
    r = gates.twin_dff(run=lambda s, f, scale, params: D.run_reference(s, f[::-1].copy(), scale=scale[::-1].copy(),
                                                                         params=params), seed=1)
    assert not r["pass"]


def test_tile_focus_check_detects_a_blurred_fusion():
    _, focus, slices, scale, dof = small_stack()
    res = D.run_reference(slices, focus, scale=scale, params=D.DffParams(fit_half=D.window_half(focus, dof)))
    good = surface.tile_focus_check(res.aif, slices, tiles=2)
    blurred = ((res.aif.astype(np.uint16)[:-1, :-1] + res.aif[1:, 1:] + 1) // 2).astype(np.uint8)
    bad = surface.tile_focus_check(blurred, [s[:-1, :-1] for s in slices], tiles=2)
    assert good["pass"] and not bad["pass"]
