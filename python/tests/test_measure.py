"""Object-plane model: Python vs the C ABI, gravity mapping, ruler ticks, the camera fit and the scale judge."""
from __future__ import annotations

import json
import math
import os
from dataclasses import replace

import numpy as np
import pytest

from holoscope.calib import Ruler, calibrate_height, fit_camera, ruler_ticks
from holoscope.gates.scale import judge_rulers
from holoscope.measure import PlaneModel, camera_down, tilt_deg

ACCEL = [0.22, 2.78, 9.81]  # the test phone on its stand (m/s^2, device frame)
W, H = 4032, 3024


def tilted(f: float = 3400.0, k1: float = 0.006, k2: float = -0.01, height: float = 107.5) -> PlaneModel:
    return PlaneModel.for_image(W, H, f, camera_down(90, True, ACCEL), height, k1, k2)


def project(m: PlaneModel, XY: np.ndarray) -> np.ndarray:
    """Plane mm -> distorted image px (inverse of PlaneModel.to_plane)."""
    d = np.asarray(m.down)
    e1, e2 = m.axes()
    Wc = m.height_mm * d[None, :] + XY[:, :1] * e1 + XY[:, 1:] * e2
    u = np.stack([m.cx + m.f * Wc[:, 0] / Wc[:, 2], m.cy + m.f * Wc[:, 1] / Wc[:, 2]], 1)
    p = u.copy()
    for _ in range(60):
        r2 = (((p - (m.cx, m.cy)) ** 2).sum(1) / m.norm ** 2)[:, None]
        p = np.array((m.cx, m.cy)) + (u - (m.cx, m.cy)) / (1 + m.k1 * r2 + m.k2 * r2 * r2)
    return p


def test_camera_down_matches_axes():
    d = camera_down(90, True, ACCEL)
    g = math.sqrt(sum(a * a for a in ACCEL))
    assert d == pytest.approx([ACCEL[1] / g, ACCEL[0] / g, ACCEL[2] / g], abs=1e-12)
    assert tilt_deg(d) == pytest.approx(15.87, abs=0.01)
    assert camera_down(0, True, [0, 0, 9.81]) == pytest.approx([0, 0, 1], abs=1e-12)
    with pytest.raises(ValueError):
        camera_down(90, True, [0, 0, 0])


def test_round_trip_and_level_case():
    m = tilted()
    XY = np.array([[x, y] for x in range(-40, 41, 10) for y in range(-30, 31, 10)], float)
    back = m.to_plane(project(m, XY))
    assert np.abs(back - XY).max() < 1e-6
    lvl = PlaneModel.for_image(W, H, 1000.0, (0, 0, 1), 100.0)
    assert lvl.distance((lvl.cx, lvl.cy), (lvl.cx + 100, lvl.cy)) == pytest.approx(10.0, abs=1e-12)


def test_python_matches_c_abi():
    try:
        from holoscope import native
        lib = native.lib()
    except Exception as e:  # noqa: BLE001
        if os.environ.get("HOLOSCOPE_REQUIRE_NATIVE") == "1":
            raise
        pytest.skip(f"native library unavailable: {e}")
    import ctypes as C
    m = tilted()
    pts = np.array([[100.5, 200.25], [2015.5, 1511.5], [3900.0, 2900.0], [10.0, 3000.0]])
    params = (C.c_double * 10)(*m.params())
    xin = (C.c_double * 8)(*pts.ravel())
    xout = (C.c_double * 8)()
    lib.hsp_plane_map.argtypes = [C.POINTER(C.c_double), C.c_int, C.POINTER(C.c_double), C.POINTER(C.c_double)]
    assert lib.hsp_plane_map(params, 4, xin, xout) == 0
    assert np.abs(np.array(list(xout)).reshape(4, 2) - m.to_plane(pts)).max() < 1e-9
    down = (C.c_double * 3)()
    lib.hsp_camera_down.argtypes = [C.c_int, C.c_int, C.POINTER(C.c_double), C.POINTER(C.c_double)]
    assert lib.hsp_camera_down(90, 1, (C.c_double * 3)(*ACCEL), down) == 0
    assert list(down) == pytest.approx(camera_down(90, True, ACCEL), abs=1e-15)


def synthetic_ruler(m: PlaneModel, start, direction, n: int, pitch: float, name: str) -> Ruler:
    s = np.arange(n, dtype=float)
    XY = np.asarray(start, float) + s[:, None] * pitch * np.asarray(direction, float)
    return Ruler(project(m, XY), s, pitch, name)


def test_fit_recovers_focal_length_and_distortion():
    truth = tilted(f=3390.0, k1=0.008, k2=-0.017)
    rulers = [synthetic_ruler(truth, (-25, 15), (1, 0), 101, 0.5, "x"),
              synthetic_ruler(replace(truth, height_mm=105.0), (30, -38), (0, 1), 80, 1.0, "y")]
    rng = np.random.default_rng(3)
    for r in rulers:
        r.points = r.points + rng.normal(0, 0.05, r.points.shape)
    start = replace(truth, f=3188.0, k1=0.0, k2=0.0)
    fitted, info = fit_camera(rulers, start)
    assert fitted.f == pytest.approx(3390.0, rel=0.01)
    assert info["rms_after_px"] < 0.1 < info["rms_before_px"]


def test_scale_judge_passes_true_model_and_fails_a_level_one():
    truth = tilted()
    rx = synthetic_ruler(truth, (-30, 10), (1, 0), 121, 0.5, "x")
    ry = synthetic_ruler(truth, (5, -25), (0, 1), 51, 1.0, "y")
    cal = calibrate_height(replace(truth, height_mm=1.0), rx.points[0], rx.points[-1], 60.0)
    meta = {"plane_model": cal.to_dict(), "scale_source": "ruler_calibration", "tilt_deg": tilt_deg(truth.down)}
    r = judge_rulers([rx, ry], meta, (H, W), step=5)
    assert r["verdict"] == "PASS" and r["x"]["intervals"] > 0 and r["y"]["intervals"] > 0
    assert cal.height_mm == pytest.approx(107.5, rel=1e-9)
    # negative control: the same photo measured as if the camera were level
    level = replace(cal, down=[0.0, 0.0, 1.0])
    level = calibrate_height(replace(level, height_mm=1.0), rx.points[0], rx.points[-1], 60.0)
    bad = judge_rulers([rx, ry], {**meta, "plane_model": level.to_dict()}, (H, W), step=5)
    assert bad["verdict"] == "FAIL"
    only_x = judge_rulers([rx], meta, (H, W), step=5)
    assert only_x["blocked_by"] == ["axis_without_truth"] and only_x["verdict"] == "FAIL"


def test_ruler_ticks_on_synthetic_image():
    rng = np.random.default_rng(7)
    h, w = 120, 1400
    img = np.full((h, w), 200.0)
    xs = 50.0 + np.arange(80) * (14.0 + 0.02 * np.arange(80))  # drifting pitch, like a tilted ruler
    xs = np.delete(xs, [17, 41])  # two ticks missing: their gaps must not shift the numbering
    cols = np.arange(w)
    for x in xs:
        img[30:90, :] -= 120.0 * np.exp(-0.5 * ((cols - x) / 1.2) ** 2)
    img += rng.normal(0, 3.0, img.shape)
    r = ruler_ticks(img, (0, 60), (w - 1, 60), 20, 14.0, 0.5, "synthetic")
    expected = np.delete(np.arange(80), [17, 41])
    assert len(r.index) == len(expected)
    assert (r.index == expected).all()
    assert np.abs(r.points[:, 0] - xs).max() < 0.25


def test_unknown_values_round_trip_as_null():
    """Focus at infinity has no plane distance: JSON null, as Plane.toJson writes it, and NaN again on reading."""
    m = PlaneModel.for_image(4032, 3024, 3400.0)
    m.height_mm = math.nan
    d = json.loads(json.dumps(m.to_dict(), allow_nan=False))
    assert d["height_mm"] is None
    back = PlaneModel.from_dict(d)
    assert math.isnan(back.height_mm) and back.f == 3400.0
