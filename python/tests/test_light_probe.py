"""G-LIGHT-3b light probe on a synthetic specular sphere lit by a near-field point light (docs/gates/CAPTURE.md)."""
from __future__ import annotations

import math

import numpy as np
import pytest

from holoscope import light_probe as lp
from holoscope.gates.light import direction_repeatability

LENS = lp.Lens(f_px=1700.0, cx=200.0, cy=200.0, k1=-0.03, k2=0.08)
C_MM = np.array([10.0, -6.0, 130.0])   # sphere centre in camera coordinates (mm)
R_MM = 3.0
T_MM = np.array([8.0, 1.0, 0.0])       # the light, near the lens


def render(lit: bool, seed: int, ss: int = 3, h: int = 400, w: int = 400) -> np.ndarray:
    rng = np.random.default_rng(seed)
    o = (np.arange(ss) + 0.5) / ss - 0.5
    acc = np.zeros((h, w))
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float64)
    for dy in o:
        for dx in o:
            d = LENS.ray(xx + dx, yy + dy)
            b = d @ C_MM
            disc = b * b - (C_MM @ C_MM - R_MM ** 2)
            hit = disc >= 0
            t = b - np.sqrt(np.where(hit, disc, 0.0))
            p = t[..., None] * d
            n = (p - C_MM) / R_MM
            ell = T_MM - p
            ell /= np.linalg.norm(ell, axis=-1, keepdims=True)
            hv = ell - d
            hv /= np.linalg.norm(hv, axis=-1, keepdims=True)
            ndl = np.clip((n * ell).sum(-1), 0, None)
            ndh = np.clip((n * hv).sum(-1), 0, None)
            sphere = 70.0 + (60.0 * ndl + 1500.0 * ndh ** 400 if lit else 0.0)
            bg = 30.0 + (20.0 if lit else 0.0)
            acc += np.where(hit, sphere, bg)
    return acc / ss ** 2 + rng.normal(0, 1.0, (h, w))


def truth_direction() -> np.ndarray:
    """The light's direction from the true specular point (brute force over the visible hemisphere)."""
    u = np.linspace(0, 2 * np.pi, 1441)
    v = np.linspace(0, np.pi, 721)
    uu, vv = np.meshgrid(u, v)
    n = np.stack([np.sin(vv) * np.cos(uu), np.sin(vv) * np.sin(uu), np.cos(vv)], -1)
    p = C_MM + R_MM * n
    view = -p / np.linalg.norm(p, axis=-1, keepdims=True)
    ell = T_MM - p
    ell /= np.linalg.norm(ell, axis=-1, keepdims=True)
    hv = ell + view
    hv /= np.linalg.norm(hv, axis=-1, keepdims=True)
    score = np.where((n * view).sum(-1) > 0, (n * hv).sum(-1), -1)
    i = np.unravel_index(np.argmax(score), score.shape)
    return ell[i]


def seed_px() -> tuple[float, float]:
    return LENS.project(C_MM / np.linalg.norm(C_MM))


def test_cone_fit_recovers_the_sphere_exactly():
    c = C_MM / np.linalg.norm(C_MM)
    alpha = math.asin(R_MM / np.linalg.norm(C_MM))
    e1, e2 = lp._basis(c)
    th = np.linspace(0, 2 * np.pi, 90, endpoint=False)
    rays = (math.cos(alpha) * c[None, :] + math.sin(alpha) * (np.cos(th)[:, None] * e1 + np.sin(th)[:, None] * e2))
    cc, a, res = lp.fit_cone(rays)
    assert lp.angle_deg(cc, c) < 1e-6 and a == pytest.approx(alpha, abs=1e-9) and np.abs(res).max() < 1e-8


def test_probe_recovers_the_light_direction():
    lit = [render(True, s) for s in range(4)]
    off = [render(False, 10 + s) for s in range(4)]
    r = lp.probe(lit, off, LENS, seed_px())
    true = truth_direction()
    err = lp.angle_deg(np.asarray(r["direction"]), true)
    assert err < 0.2, (err, r)  # 0.17 deg here: the lobe's centroid sits ~0.06 px off the exact specular point
    assert r["alpha_deg"] == pytest.approx(math.degrees(math.asin(R_MM / np.linalg.norm(C_MM))), abs=0.01)
    assert 0 < r["sigma_deg"] < 0.5 and r["silhouette_from"] == "off" and r["edge_points"] >= 170
    # a near-field light: the direction from the sphere differs from the direction to the camera by several degrees
    assert lp.angle_deg(true, -C_MM) > 3.0


def test_wrong_radius_or_centroid_moves_the_direction():
    """Negative controls: the answer depends on the fitted radius and the centroid as the method says."""
    lit = [render(True, s) for s in range(4)]
    off = [render(False, 10 + s) for s in range(4)]
    r = lp.probe(lit, off, LENS, seed_px())
    c, a = np.asarray(r["centre_dir"]), math.radians(r["alpha_deg"])
    hx, hy = r["centroid_px"]
    good = np.asarray(r["direction"])
    # near the sphere's centre (light beside the lens) the normal barely depends on the radius: 5 % moves the
    # direction ~0.18 deg, 20 % ~0.6 deg; the centroid dominates: about 2 / r_px rad per pixel (2.9 deg at r = 39 px)
    bad_r5 = lp.light_direction(LENS.ray(hx, hy), c, a * 1.05)[0]
    bad_r20 = lp.light_direction(LENS.ray(hx, hy), c, a * 1.2)[0]
    bad_c = lp.light_direction(LENS.ray(hx + 2.0, hy), c, a)[0]
    assert 0.1 < lp.angle_deg(bad_r5, good) < lp.angle_deg(bad_r20, good)
    assert lp.angle_deg(bad_r20, good) > 0.5
    assert lp.angle_deg(bad_c, good) == pytest.approx(math.degrees(2 * 2.0 / r["sphere_radius_px"]), rel=0.1)


def test_direction_repeatability_judge():
    base = np.array([0.1, -0.05, -1.0])
    base /= np.linalg.norm(base)
    e1, e2 = lp._basis(base)
    rng = np.random.default_rng(0)

    def jitter(deg: float) -> list[np.ndarray]:
        return [base + math.radians(deg) * (rng.normal() * e1 + rng.normal() * e2) / math.sqrt(2) for _ in range(5)]

    ok = direction_repeatability(jitter(0.1), [0.2] * 5, base)
    assert ok["pass"] and ok["verdict"] == "PASS" and ok["std_deg"] < 0.5, ok
    assert not direction_repeatability(jitter(1.5), [0.2] * 5, base)["b_repeat"]          # scatter too large
    assert not direction_repeatability(jitter(0.1), [0.2, 0.2, 0.7, 0.2, 0.2], base)["a_sigma"]  # one capture too vague
    tilted = base + math.radians(15) * e1
    assert not direction_repeatability(jitter(0.1), [0.2] * 5, tilted)["c_prior"]          # disagrees with the prior
    assert direction_repeatability(jitter(0.1)[:4], [0.2] * 4, base)["verdict"] == "UNMEASURED"
