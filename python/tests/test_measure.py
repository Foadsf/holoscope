"""Object-plane model: Python vs the C ABI, gravity mapping, ruler ticks, the camera fit and the scale judge."""
from __future__ import annotations

import json
import math
import os
from dataclasses import replace

import numpy as np
import pytest

from holoscope.calib import (Ruler, angle_deg, calibrate_height, fit_camera, fit_pose, rotate_down, ruler_pitch,
                             ruler_ticks)
from holoscope.gates.scale import judge_rulers
from holoscope.measure import PlaneModel, camera_down, rotate_like, tilt_deg, unit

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


def test_sideways_and_non_unit_down():
    """Gravity along the camera x axis (the phone on its side) gave NaN plane coordinates for a hit, and a non-unit
    down scaled every distance (issue #91). Truth without plane axes: h d + a u + b v with u, v normal to d."""
    near = [[math.cos(e), math.sin(e), 0.0] for e in (1e-7, 1e-5)]  # either side of the switch to camera y
    for d in ([1.0, 0.0, 0.0], [-1.0, 0.0, 0.0], *near):
        m = PlaneModel.for_image(W, H, 1000.0, d, 100.0)
        dd = np.asarray(d)
        u, v = np.array([-dd[1], dd[0], 0.0]), np.array([0.0, 0.0, 1.0])
        Wp = [100.0 * dd + a * u + b * v for a, b in ((5.0, 300.0), (-7.0, 340.0))]
        px = [(m.cx + m.f * w[0] / w[2], m.cy + m.f * w[1] / w[2]) for w in Wp]
        assert np.isfinite(m.to_plane(px)).all()
        assert m.distance(*px) == pytest.approx(math.hypot(12.0, 40.0), abs=1e-9)
        e1, e2 = m.axes()
        assert np.abs(np.array([e1 @ e1, e2 @ e2, e1 @ e2, e1 @ dd, e2 @ dd]) - [1, 1, 0, 0, 0]).max() < 1e-12
    t = tilted()
    pts = np.array([[900.0, 700.0], [3000.0, 2500.0]])
    assert np.abs(replace(t, down=[2.5 * x for x in t.down]).to_plane(pts) - t.to_plane(pts)).max() < 1e-9
    assert np.isnan(replace(t, down=[0.0, 0.0, 0.0]).to_plane(pts)).all()


def test_python_matches_c_abi():
    try:
        from holoscope import native
        lib = native.lib()
    except Exception as e:  # noqa: BLE001
        if os.environ.get("HOLOSCOPE_REQUIRE_NATIVE") == "1":
            raise
        pytest.skip(f"native library unavailable: {e}")
    import ctypes as C
    pts = np.array([[100.5, 200.25], [2015.5, 1511.5], [3900.0, 2900.0], [10.0, 3000.0]])
    lib.hsp_plane_map.argtypes = [C.POINTER(C.c_double), C.c_int, C.POINTER(C.c_double), C.POINTER(C.c_double)]
    m = tilted()
    # the test phone's pose, the phone on its side (issue #91) and a non-unit down
    for mm in (m, replace(m, down=[1.0, 0.0, 0.0]), replace(m, down=[2.5 * x for x in m.down])):
        params = (C.c_double * 10)(*mm.params())
        xin = (C.c_double * 8)(*pts.ravel())
        xout = (C.c_double * 8)()
        assert lib.hsp_plane_map(params, 4, xin, xout) == 0
        c_out, py_out = np.array(list(xout)).reshape(4, 2), mm.to_plane(pts)
        assert (np.isnan(c_out) == np.isnan(py_out)).all() and np.isfinite(py_out).any()
        assert np.nanmax(np.abs(c_out - py_out)) < 1e-9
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
    assert only_x["blocked_by"] == ["axis_without_truth"] and only_x["verdict"] == "UNMEASURED"
    # the y axis was not measured at all: unmeasured, not failed (PY-15)


def card_bench(tilt_deg_off: float):
    """A card whose normal is ``tilt_deg_off`` from gravity (about the camera x axis): two x rulers to fit (the mm
    ruler and the grid's top ruler), a y ruler and an inch ruler held out, 0.1 px tick noise."""
    g = camera_down(90, True, ACCEL)
    card = replace(tilted(), down=rotate_down(g, math.radians(tilt_deg_off), 0.0))
    rng = np.random.default_rng(11)
    fit = [synthetic_ruler(card, (-25, 20), (1, 0), 101, 0.5, "card_mm"),
           synthetic_ruler(card, (-28, -15), (1, 0), 26, 1.0, "grid_top")]
    val = [synthetic_ruler(card, (-29, -14), (0, 1), 26, 1.0, "grid_left"),
           synthetic_ruler(card, (-25, 23), (1, 0), 40, 1.27, "card_inch")]
    for r in fit + val:
        r.points = r.points + rng.normal(0, 0.1, r.points.shape)
    return g, card, fit, val


def test_rotate_like_and_rotate_down():
    a, b = unit([0.2, 0.1, 1.0]), unit([-0.1, 0.3, 1.0])
    assert rotate_like(a, b, a) == pytest.approx(b, abs=1e-12)
    assert rotate_like(a, a, [0.3, 0.4, 0.5]) == pytest.approx([0.3, 0.4, 0.5], abs=1e-12)
    n = unit([0.25, 0.0, 1.0])
    assert angle_deg(rotate_like(a, b, n), n) == pytest.approx(angle_deg(a, b), abs=0.3)  # a rotation, not a scale
    assert angle_deg(rotate_down([0, 0, 1], 0.01, 0.0), [0, 0, 1]) == pytest.approx(math.degrees(0.01), abs=1e-9)


def test_fit_pose_recovers_the_plane_from_the_image():
    g, card, fit, val = card_bench(3.0)
    start = replace(card, down=g, height_mm=card.height_mm * 1.02, k1=0.0, k2=0.0)
    fitted, info = fit_pose(fit, start)
    assert info["normal_vs_gravity_deg"] == pytest.approx(angle_deg(g, card.down), abs=0.2)
    assert angle_deg(fitted.down, card.down) < 4 * math.degrees(math.hypot(info["sigma"]["tx"], info["sigma"]["ty"]))
    assert fitted.height_mm == pytest.approx(card.height_mm, rel=1e-3)
    assert info["rms_after_px"] < 0.15 < info["rms_before_px"]
    for r in val:  # held-out rulers measure their true pitch with the fitted model
        assert ruler_pitch(fitted, r) == pytest.approx(r.pitch_mm, rel=5e-4), r.name


def test_scale_judge_holds_out_validation_rulers():
    g, card, fit, val = card_bench(3.0)
    roles = {**{r.name: "fit" for r in fit}, **{r.name: "validate" for r in val}}
    fitted, _ = fit_pose(fit, replace(card, down=g, k1=0.0, k2=0.0))
    meta = {"plane_model": fitted.to_dict(), "scale_source": "image_calibration"}
    ok = judge_rulers(fit + val, meta, (H, W), step=3, roles=roles)
    assert ok["verdict"] == "PASS" and ok["verdict_basis"].startswith("hold-out")
    assert set(ok["y"]["rulers"]) == {"grid_left"} and set(ok["x"]["rulers"]) == {"card_inch"}
    assert ok["fit_x"]["verdict"] == "PASS" and ok["y"]["evaluable"] == ok["y"]["intervals"]
    # negative control: the plane from gravity alone, its height fitted on the same rulers
    grav, _ = fit_pose(fit, replace(card, down=g, k1=0.0, k2=0.0), free=("k1", "k2", "height_mm"))
    bad = judge_rulers(fit + val, {**meta, "plane_model": grav.to_dict()}, (H, W), step=3, roles=roles)
    assert bad["verdict"] == "FAIL"
    # a truth too uncertain for the tolerance is not evaluated
    rough = judge_rulers(fit + val, meta, (H, W), step=3, roles=roles, card_rel=0.002)
    assert rough["y"]["verdict"] == "UNMEASURED" and "axis_without_truth" in rough["blocked_by"]
    # the card's absolute scale (scanner-limited) enters every interval: 0.36 % (k = 2) > 0.5 % / 3 everywhere
    absolute = judge_rulers(fit + val, meta, (H, W), step=3, roles=roles, card_abs=0.0036)
    assert absolute["x"]["verdict"] == absolute["y"]["verdict"] == "UNMEASURED"
    assert absolute["fit_x"]["verdict"] == "UNMEASURED" and absolute["card_abs_uncertainty"] == 0.0036
    # just under a third of 0.5 % it does not block on its own
    edge = judge_rulers(fit + val, meta, (H, W), step=3, roles=roles, card_abs=0.0015)
    assert edge["x"]["evaluable"] > 0
    # the scale-free ratios ignore the absolute scale: same with and without it, and near nominal on a true card
    rel = {(d["ruler"], d["against"]): d for d in absolute["relative"]}
    assert rel == {(d["ruler"], d["against"]): d for d in ok["relative"]}
    inch_mm = rel[("card_inch", "card_mm")]
    assert inch_mm["nominal_ratio"] == pytest.approx(1.27 / 0.5)
    assert abs(inch_mm["rel_deviation"]) < max(inch_mm["u_rel_k2"], 2e-4)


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
