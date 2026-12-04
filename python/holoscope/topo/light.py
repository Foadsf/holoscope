"""Shape from light with rear sources at known positions and a static phone (docs/gates/TOPO.md, "Light").

Frames are linear (RAW-like): an unlit frame I0 (room light only) and one frame per source k (room plus source k), at
the same exposure and pose. The room fills every source's shadows, so q_k = (I_k - I0) / I0 is free of albedo on a
Lambertian surface and a cast shadow of source k is a dip in q_k. A shadow is stereo between the source and the lens:
a step dz at distance z, lit by a source offset b from the lens, casts a shadow whose length along the image direction
of b is f_px * |b| * dz / z^2 pixels, whatever the edge's orientation; it can be far below a pixel and still be
measured, as the area of the dip (a blur moves light about but keeps the area). Nothing here assumes flat or flush
parts: each edge gives its own step. numpy only.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np


def _box(a: np.ndarray, r: int) -> np.ndarray:
    """Mean over a (2r+1)^2 window, edges replicated (cumulative sums: O(1) per pixel)."""
    p = np.pad(a.astype(np.float64), r + 1, mode="edge")
    c = p.cumsum(0).cumsum(1)
    k = 2 * r + 1
    s = c[k:, k:] - c[:-k, k:] - c[k:, :-k] + c[:-k, :-k]
    return s[:a.shape[0], :a.shape[1]] / (k * k)


def _robust_sd(x: np.ndarray) -> float:
    x = x[np.isfinite(x)]
    return float(1.4826 * np.median(np.abs(x - np.median(x)))) if x.size else float("nan")


def _sample(a: np.ndarray, x: np.ndarray, y: np.ndarray) -> np.ndarray:
    h, w = a.shape
    x = np.clip(x, 0, w - 1.001)
    y = np.clip(y, 0, h - 1.001)
    i, j = np.floor(y).astype(int), np.floor(x).astype(int)
    fy, fx = y - i, x - j
    return (a[i, j] * (1 - fx) + a[i, j + 1] * fx) * (1 - fy) + (a[i + 1, j] * (1 - fx) + a[i + 1, j + 1] * fx) * fy


def q_map(lit: np.ndarray, unlit: np.ndarray, min_unlit: float = 20.0, sat: float = 4000.0) -> np.ndarray:
    """(lit - unlit) / unlit, NaN where unlit is too dark or lit is saturated."""
    L, U = lit.astype(np.float64), unlit.astype(np.float64)
    q = (L - U) / np.maximum(U, 1e-9)
    q[(U < min_unlit) | (L >= sat)] = np.nan
    return q


def ratio_suppression(i1: np.ndarray, i2: np.ndarray, unlit: np.ndarray, ink: np.ndarray, paper: np.ndarray) -> dict:
    """G-TOPO-RATIO-1's measure: how much of the ink/paper contrast of the lit frames survives in the ratio of the two
    sources' isolated images. Returns the median |ln| contrasts and their quotient (smaller is better; gate 0.1)."""
    a = i1.astype(np.float64) - unlit
    b = i2.astype(np.float64) - unlit
    ok = (a > 0) & (b > 0)
    lr = np.where(ok, np.log(np.where(ok, a, 1) / np.where(ok, b, 1)), np.nan)
    l1 = np.log(np.maximum(i1.astype(np.float64), 1))
    l2 = np.log(np.maximum(i2.astype(np.float64), 1))
    c_r = abs(np.nanmedian(lr[ink & ok]) - np.nanmedian(lr[paper & ok]))
    c_1 = abs(np.median(l1[ink]) - np.median(l1[paper]))
    c_2 = abs(np.median(l2[ink]) - np.median(l2[paper]))
    return {"ratio_contrast": float(c_r), "lit_contrast": [float(c_1), float(c_2)],
            "suppression": float(c_r / max(min(c_1, c_2), 1e-9))}


@dataclass
class Shadows:
    """Per source: the dip map D = 1 - q / background (1 in a full shadow), the shadow direction in the image (unit,
    away from the source), the starts of shadows (low side of a depth edge, next to it) and their dip areas in px."""
    dip: np.ndarray
    direction: np.ndarray
    start: np.ndarray  # bool map
    area_px: np.ndarray  # dip area along `direction` from each start (NaN elsewhere)
    noise: float


def shadows(q: np.ndarray, source_cam: np.ndarray, bg_r: int = 15, k_sig: float = 5.0, reach_px: int = 10,
            along: int = 3) -> Shadows:
    """Shadow dips of one source. source_cam: its position in the camera frame (x right, y down, z forward), metres;
    a source in the lens plane has its epipole at infinity along (x, y), and shadows point the other way."""
    d = -np.asarray(source_cam[:2], float)
    d = d / np.linalg.norm(d)
    qq = np.where(np.isfinite(q), q, 0.0)
    w = np.isfinite(q).astype(np.float64)
    bg = _box(qq, bg_r) / np.maximum(_box(w, bg_r), 1e-9)
    for _ in range(2):  # exclude the dips themselves from the background
        keep = w * (qq > 0.8 * bg)
        bg = _box(qq * keep, bg_r) / np.maximum(_box(keep, bg_r), 1e-9)
    D = np.where(np.isfinite(q) & (bg > 0), 1.0 - qq / np.maximum(bg, 1e-9), np.nan)
    h, wd = D.shape
    yy, xx = np.mgrid[0:h, 0:wd].astype(np.float64)
    if along:  # average along the edge (across the shadow direction), where a shadow is the same
        Dz0 = np.nan_to_num(D, nan=0.0)
        D = np.where(np.isfinite(D), sum(_sample(Dz0, xx - j * d[1], yy + j * d[0])
                                         for j in range(-along, along + 1)) / (2 * along + 1), np.nan)
    sd = _robust_sd(D)
    thr = k_sig * sd
    Dz = np.nan_to_num(D, nan=0.0)
    prev = _sample(Dz, xx - d[0], yy - d[1])
    start = (Dz > thr) & (prev <= thr)
    area = np.full(D.shape, np.nan)
    ys, xs = np.nonzero(start)
    if len(ys):
        acc = np.zeros(len(ys))
        for j in range(0, reach_px + 1):
            v = _sample(Dz, xs + j * d[0], ys + j * d[1])
            acc += np.where(v > -thr, v, 0.0)  # a dip, not the noise below zero after it ends
        # also take the sub-pixel part that blur moved onto the lit pixel before the start
        acc += np.clip(_sample(Dz, xs - d[0], ys - d[1]), 0, None)
        area[ys, xs] = acc
    return Shadows(D, d, start, area, sd)


def depth_edges(sh: dict[str, Shadows], min_area_px: float = 0.08) -> dict:
    """Union of the sources' shadow starts with enough dip area: the depth edge map (low side), and for each, the
    pixel one step toward the source, which is on the higher side."""
    edge = np.zeros(next(iter(sh.values())).dip.shape, bool)
    for s in sh.values():
        edge |= s.start & np.nan_to_num(s.area_px > min_area_px, nan=False)
    return {"edge": edge}


def step_from_shadow(area_px: float, b_m: float, z_m: float, f_px: float) -> float:
    """dz = area * z^2 / (f_px * |b|): the step whose shadow has that area along the source direction."""
    return area_px * z_m ** 2 / (f_px * b_m)


def shadow_tolerance(z_m: float, f_px: float, b_m: float, dz_m: float, delta_w_px: float = 0.05) -> float:
    """T_s = 3 * delta_w * z^2 / (f_px * b) + 0.1 * dz (b calibration)."""
    return 3 * delta_w_px * z_m ** 2 / (f_px * b_m) + 0.1 * dz_m
