"""Depth and height maps, plane fits and the measures the topography gates read (twin and phone alike)."""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from .dff import DffResult, cell_centres, modified_laplacian, warp_nearest


def depth_mm(res: DffResult) -> tuple[np.ndarray, np.ndarray]:
    """Object distance (mm) and its standard uncertainty from the peak focus distance in diopters (z = 1/D)."""
    d = res.depth_d.astype(np.float64)
    with np.errstate(divide="ignore", invalid="ignore"):
        z = 1000.0 / d
        sz = 1000.0 * res.sigma_d.astype(np.float64) / (d * d)
    return z, sz


def cell_grid(res: DffResult, w: int, h: int) -> tuple[np.ndarray, np.ndarray]:
    gh, gw = res.depth_d.shape
    return np.meshgrid(cell_centres(gw, res.stride, w), cell_centres(gh, res.stride, h))


def robust_std(x: np.ndarray) -> float:
    x = np.asarray(x, dtype=float)
    x = x[np.isfinite(x)]
    if x.size == 0:
        return float("nan")
    return float(1.4826 * np.median(np.abs(x - np.median(x))))


@dataclass
class Plane:
    coef: np.ndarray  # z = c0 + c1 * x + c2 * y
    rms: float
    n: int

    def __call__(self, x: np.ndarray, y: np.ndarray) -> np.ndarray:
        return self.coef[0] + self.coef[1] * x + self.coef[2] * y


def fit_plane(x: np.ndarray, y: np.ndarray, z: np.ndarray, mask: np.ndarray | None = None, iters: int = 3,
              clip: float = 3.0) -> Plane:
    """Least-squares plane with iterative clipping at clip robust standard deviations."""
    m = np.isfinite(z) if mask is None else (mask & np.isfinite(z))
    xs, ys, zs = x[m].astype(float), y[m].astype(float), z[m].astype(float)
    keep = np.ones(xs.size, bool)
    coef = np.zeros(3)
    for _ in range(max(1, iters)):
        A = np.stack([np.ones(keep.sum()), xs[keep], ys[keep]], axis=1)
        coef = np.linalg.lstsq(A, zs[keep], rcond=None)[0]
        res = zs - (coef[0] + coef[1] * xs + coef[2] * ys)
        s = robust_std(res[keep])
        if not np.isfinite(s) or s == 0:
            break
        keep = np.abs(res) <= clip * s
    res = zs[keep] - (coef[0] + coef[1] * xs[keep] + coef[2] * ys[keep])
    return Plane(coef, float(np.sqrt(np.mean(res ** 2))) if res.size else float("nan"), int(keep.sum()))


def plane_tilt_deg(p: Plane, mm_per_px_x: float, mm_per_px_y: float) -> float:
    """Angle between the plane z(x, y) (z in mm, x, y in px) and the image plane."""
    gx, gy = p.coef[1] / mm_per_px_x, p.coef[2] / mm_per_px_y
    return float(np.degrees(np.arctan(np.hypot(gx, gy))))


def tile_focus_check(aif: np.ndarray, slices: list[np.ndarray], scale: np.ndarray | None = None, tiles: int = 4,
                     noise_ml: float | None = None) -> dict:
    """G-HEIGHT-3: mean modified Laplacian of the fused image against every input slice, per tile of a tiles x tiles
    grid. The slices are compared as captured (scale None) or on the reference grid by the same nearest-neighbour
    lookup the fused image uses (scale given). A tile has texture if some slice's mean focus measure exceeds the noise
    floor (default: 1.5 x the lowest tile mean over all slices)."""
    h, w = aif.shape
    ml_f = modified_laplacian(aif).astype(np.float64)
    mls = [modified_laplacian(s if scale is None else warp_nearest(s, float(scale[i]))).astype(np.float64)
           for i, s in enumerate(slices)]
    ys = np.linspace(0, h, tiles + 1).astype(int)
    xs = np.linspace(0, w, tiles + 1).astype(int)
    per = []
    for i in range(tiles):
        for j in range(tiles):
            sl = (slice(ys[i], ys[i + 1]), slice(xs[j], xs[j + 1]))
            per.append((float(ml_f[sl].mean()), [float(m[sl].mean()) for m in mls]))
    floor = noise_ml if noise_ml is not None else 1.5 * min(min(s) for _, s in per)
    rows, ok = [], True
    for k, (f, s) in enumerate(per):
        textured = max(s) > floor
        win = (f > max(s)) if textured else None
        ok &= (win is not False)
        rows.append({"tile": k, "fused": f, "best_slice": max(s), "best_index": int(np.argmax(s)), "textured": textured,
                     "pass": win})
    return {"tiles": rows, "noise_floor": floor, "pass": bool(ok), "textured_tiles": sum(r["textured"] for r in rows)}
