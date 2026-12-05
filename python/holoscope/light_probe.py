"""Light probe for G-LIGHT-3b (docs/gates/CAPTURE.md): a light's direction from a specular sphere's highlight.

The sphere's image is the cone of rays at angle alpha about its centre direction c (exact under perspective). The
highlight's ray meets the sphere with centre c and radius sin(alpha); the light direction is the view ray mirrored
about the normal there. Neither depends on the sphere's true size or distance.

    probe(lit, off, lens, seed) -> {"direction", "sigma_deg", ...}

`lit` and `off` are lists of images (torch-lit and torch-off frames, same exposure); `lens` maps pixels to rays.

The propagated sigma covers noise (centroid scatter, radius fit) only. The highlight's centroid is not exactly the
specular point: on the synthetic sphere in tests/test_light_probe.py (39 px radius, a light beside the lens) it sits
about 0.06 px off, which is 0.17 deg of direction. The direction moves about 2 / r_px rad per pixel of centroid and
depends only weakly on the radius when the highlight is near the sphere's centre.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

import numpy as np

from .calib import bilinear
from .gates.light import highlight_centroid as _centroid


@dataclass
class Lens:
    """Pinhole with two radial terms, in the pixel grid of the images it is used on."""
    f_px: float
    cx: float
    cy: float
    k1: float = 0.0
    k2: float = 0.0

    @staticmethod
    def from_calibration(lens: dict[str, float], full_size: tuple[int, int], grid: float = 1.0,
                         crop: tuple[int, int, int, int] | None = None) -> "Lens":
        """The app's lens calibration ({f_px, width, k1, k2}), principal point at the full frame's centre, mapped
        to a crop (x, y, w, h in full-frame px) and a grid (image px per full-frame px)."""
        fw, fh = full_size
        f = float(lens["f_px"]) * fw / float(lens["width"])
        x0, y0 = (crop[0], crop[1]) if crop else (0, 0)
        return Lens(f * grid, (fw / 2 - x0) * grid, (fh / 2 - y0) * grid, float(lens.get("k1", 0.0)),
                    float(lens.get("k2", 0.0)))

    def ray(self, x, y) -> np.ndarray:
        """Unit rays (..., 3) of pixels (x, y): normalised, then undistorted by fixed-point iteration."""
        xd = (np.asarray(x, np.float64) - self.cx) / self.f_px
        yd = (np.asarray(y, np.float64) - self.cy) / self.f_px
        xu, yu = xd.copy(), yd.copy()
        for _ in range(20):
            r2 = xu * xu + yu * yu
            s = 1 + self.k1 * r2 + self.k2 * r2 * r2
            xu, yu = xd / s, yd / s
        v = np.stack([xu, yu, np.ones_like(xu)], axis=-1)
        return v / np.linalg.norm(v, axis=-1, keepdims=True)

    def project(self, d) -> tuple[float, float]:
        d = np.asarray(d, np.float64)
        xu, yu = d[0] / d[2], d[1] / d[2]
        r2 = xu * xu + yu * yu
        s = 1 + self.k1 * r2 + self.k2 * r2 * r2
        return float(self.cx + self.f_px * xu * s), float(self.cy + self.f_px * yu * s)


def blob_init(img: np.ndarray, seed: tuple[float, float]) -> tuple[float, float, float, float]:
    """Centre (x, y), radius and threshold of the connected region containing the seed that lies beyond the
    midpoint between the background median and the sphere median (a 15 x 15 patch at the seed)."""
    a = np.asarray(img, np.float64)
    sx, sy = int(round(seed[0])), int(round(seed[1]))
    bg = float(np.median(a))
    fg = float(np.median(a[max(0, sy - 7): sy + 8, max(0, sx - 7): sx + 8]))
    thr = 0.5 * (bg + fg)
    m = a > thr if fg > bg else a < thr
    if not m[sy, sx]:
        raise ValueError("seed is not on the sphere")
    reg = np.zeros_like(m)
    reg[sy, sx] = True
    while True:  # grow within m until stable (4-connectivity)
        g = reg.copy()
        g[1:] |= reg[:-1]
        g[:-1] |= reg[1:]
        g[:, 1:] |= reg[:, :-1]
        g[:, :-1] |= reg[:, 1:]
        g &= m
        if (g == reg).all():
            break
        reg = g
    yy, xx = np.nonzero(reg)
    return float(xx.mean()), float(yy.mean()), math.sqrt(len(xx) / math.pi), thr


def edge_points(img: np.ndarray, cx: float, cy: float, r: float, n: int = 180, step: float = 0.25) -> np.ndarray:
    """(n, 2) subpixel edge points: on each radial line from 0.6 r to 1.4 r, the maximum of the absolute radial
    gradient, refined by a parabola through the peak sample and its neighbours."""
    a = np.asarray(img, np.float64)
    s = np.arange(0.6 * r, 1.4 * r, step)
    pts = []
    for th in np.linspace(0, 2 * np.pi, n, endpoint=False):
        x, y = cx + s * math.cos(th), cy + s * math.sin(th)
        p = bilinear(a, x, y)
        g = np.abs(np.gradient(p, step))
        k = int(np.argmax(g[1:-1])) + 1
        den = g[k - 1] - 2 * g[k] + g[k + 1]
        dk = 0.5 * (g[k - 1] - g[k + 1]) / den if den < 0 else 0.0
        sk = s[k] + dk * step
        pts.append((cx + sk * math.cos(th), cy + sk * math.sin(th)))
    return np.asarray(pts)


def _basis(c: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    t = np.array([1.0, 0.0, 0.0]) if abs(c[0]) < 0.9 else np.array([0.0, 1.0, 0.0])
    e1 = np.cross(c, t)
    e1 /= np.linalg.norm(e1)
    return e1, np.cross(c, e1)


def fit_cone(rays: np.ndarray, iters: int = 50) -> tuple[np.ndarray, float, np.ndarray]:
    """Centre direction c and half-angle alpha minimising sum (angle(ray_i, c) - alpha)^2 (Gauss-Newton on a
    tangent-plane parameterisation of c). Returns (c, alpha, residuals in rad)."""
    c = rays.mean(axis=0)
    c /= np.linalg.norm(c)
    alpha = float(np.mean(np.arccos(np.clip(rays @ c, -1, 1))))
    for _ in range(iters):
        e1, e2 = _basis(c)

        def resid(p: np.ndarray) -> np.ndarray:
            cc = c + p[0] * e1 + p[1] * e2
            cc /= np.linalg.norm(cc)
            return np.arccos(np.clip(rays @ cc, -1, 1)) - p[2]

        p0 = np.array([0.0, 0.0, alpha])
        r0 = resid(p0)
        J = np.empty((len(rays), 3))
        for j, h in enumerate((1e-7, 1e-7, 1e-9)):
            dp = np.zeros(3)
            dp[j] = h
            J[:, j] = (resid(p0 + dp) - resid(p0 - dp)) / (2 * h)
        step = np.linalg.lstsq(J, -r0, rcond=None)[0]
        p = p0 + step
        c = c + p[0] * e1 + p[1] * e2
        c /= np.linalg.norm(c)
        alpha = float(p[2])
        if np.linalg.norm(step) < 1e-12:
            break
    return c, alpha, np.arccos(np.clip(rays @ c, -1, 1)) - alpha


def fit_cone_robust(rays: np.ndarray) -> tuple[np.ndarray, float, np.ndarray, np.ndarray]:
    """fit_cone, then once more without the points beyond 3 robust sigma (MAD). Returns (c, alpha, residuals, kept)."""
    c, a, r = fit_cone(rays)
    sig = 1.4826 * float(np.median(np.abs(r - np.median(r))))
    keep = np.abs(r) <= 3 * sig if sig > 0 else np.ones(len(r), bool)
    c, a, r = fit_cone(rays[keep])
    return c, a, r, keep


def light_direction(d: np.ndarray, c: np.ndarray, alpha: float) -> tuple[np.ndarray, np.ndarray] | None:
    """Mirror direction at the point where ray d meets the sphere (centre c, |c| = 1, radius sin alpha), and the
    normal there; None when the ray misses."""
    rr = math.sin(alpha)
    b = float(d @ c)
    disc = b * b - (1.0 - rr * rr)
    if disc < 0:
        return None
    p = (b - math.sqrt(disc)) * d
    n = (p - c) / rr
    v = -d
    ell = 2 * float(n @ v) * n - v
    return ell / np.linalg.norm(ell), n


def angle_deg(a: np.ndarray, b: np.ndarray) -> float:
    return math.degrees(math.acos(max(-1.0, min(1.0, float(np.dot(a, b) / (np.linalg.norm(a) * np.linalg.norm(b)))))))


def probe(lit: list[np.ndarray], off: list[np.ndarray], lens: Lens, seed: tuple[float, float],
          contrast_min: float = 20.0, n_edges: int = 180) -> dict[str, Any]:
    """G-LIGHT-3b on one capture (method in docs/gates/CAPTURE.md)."""
    L = np.mean([np.asarray(x, np.float64) for x in lit], axis=0)
    O = np.mean([np.asarray(x, np.float64) for x in off], axis=0)
    cx0, cy0, r0, _ = blob_init(O, seed) if abs(_contrast(O, seed)) >= contrast_min else blob_init(L, seed)
    sil = "off" if abs(_contrast(O, seed)) >= contrast_min else "lit"
    pts = edge_points(O if sil == "off" else L, cx0, cy0, r0, n_edges)
    rays = lens.ray(pts[:, 0], pts[:, 1])
    c, alpha, res, keep = fit_cone_robust(rays)
    ccx, ccy = lens.project(c)
    r_px = lens.f_px * math.tan(alpha)
    yy, xx = np.mgrid[0:L.shape[0], 0:L.shape[1]]
    disc = (xx - ccx) ** 2 + (yy - ccy) ** 2 <= (0.9 * r_px) ** 2
    torch = L - O
    hx, hy = _centroid(torch, disc)
    pairs = [_centroid(np.asarray(a, np.float64) - np.asarray(b, np.float64), disc) for a, b in zip(lit, off)]
    pc = np.asarray(pairs)
    se = pc.std(axis=0, ddof=1) / math.sqrt(len(pc)) if len(pc) > 1 else np.array([math.nan, math.nan])
    sig_alpha = float(np.sqrt(np.mean(res ** 2)) / math.sqrt(len(res)))
    out0 = light_direction(lens.ray(hx, hy), c, alpha)
    if out0 is None:
        return {"error": "the highlight's ray misses the fitted sphere", "centroid_px": [hx, hy]}
    ell, n = out0

    def ldir(x: float, y: float, a: float) -> np.ndarray:
        o = light_direction(lens.ray(x, y), c, a)
        return o[0] if o else ell

    sx = 0.5 * angle_deg(ldir(hx + se[0], hy, alpha), ldir(hx - se[0], hy, alpha))
    sy = 0.5 * angle_deg(ldir(hx, hy + se[1], alpha), ldir(hx, hy - se[1], alpha))
    sa = 0.5 * angle_deg(ldir(hx, hy, alpha + sig_alpha), ldir(hx, hy, alpha - sig_alpha))
    sc = math.hypot(sx, sy)
    return {"direction": ell.tolist(), "normal": n.tolist(), "sigma_deg": math.hypot(sc, sa),
            "sigma_centroid_deg": sc, "sigma_radius_deg": sa, "centroid_px": [hx, hy],
            "centroid_se_px": se.tolist(), "pair_centroids_px": pc.tolist(), "centre_dir": c.tolist(),
            "alpha_deg": math.degrees(alpha), "sphere_centre_px": [ccx, ccy], "sphere_radius_px": r_px,
            "edge_points": int(keep.sum()), "edge_points_dropped": int((~keep).sum()),
            "fit_rms_deg": math.degrees(float(np.sqrt(np.mean(res ** 2)))), "silhouette_from": sil,
            "highlight_peak": float(np.where(disc, torch, -np.inf).max())}


def _contrast(img: np.ndarray, seed: tuple[float, float]) -> float:
    a = np.asarray(img, np.float64)
    sx, sy = int(round(seed[0])), int(round(seed[1]))
    return float(np.median(a[max(0, sy - 7): sy + 8, max(0, sx - 7): sx + 8]) - np.median(a))
