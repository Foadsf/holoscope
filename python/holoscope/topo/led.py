"""LED surface cues: gloss from lit and unlit frames at a fixed pose (G-TOPO-LED-1).

The LED sits beside the lens. On a diffuse (Lambertian) surface, the ratio of LED light to ambient light,
q = (lit - unlit) / unlit, does not depend on the surface's albedo: both lights scale with the same albedo, so q
varies only slowly with position (LED fall-off, the room's light field). A glossy surface breaks that: it reflects
the LED into the lens only where its normal bisects the view and LED directions. Elsewhere it mirrors the room, not
the LED. So its q is far above or far below the smooth diffuse field. The specular index of a cell is |ln q - ln q_d|
in robust standard deviations, where q_d is a low-order surface fitted robustly to all cells, most of which are
diffuse. Saturated lit cells are glossy highlights.

Static pose only: the normals and lobe widths that need a tilt sweep with IMU are in `rough.lobe_width` and the
pending handheld mode.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np


@dataclass
class GlossMap:
    cell: int
    log_q: np.ndarray  # (gh, gw) ln((lit - unlit) / unlit), NaN where too dark
    diffuse_fit: np.ndarray  # (gh, gw) the robust smooth field
    index: np.ndarray  # (gh, gw) |log_q - fit| / robust sd
    saturated: np.ndarray  # (gh, gw) fraction of saturated lit pixels
    glossy: np.ndarray  # (gh, gw) bool
    sd: float


def _cells(img: np.ndarray, cell: int) -> np.ndarray:
    h, w = img.shape
    gh, gw = h // cell, w // cell
    return img[:gh * cell, :gw * cell].reshape(gh, cell, gw, cell).astype(np.float64).mean(axis=(1, 3))


def _poly_terms(x: np.ndarray, y: np.ndarray, order: int) -> np.ndarray:
    return np.stack([x ** i * y ** j for i in range(order + 1) for j in range(order + 1 - i)], axis=-1)


def gloss_map(lit: np.ndarray, unlit: np.ndarray, cell: int = 32, order: int = 3, min_unlit: float = 8.0,
              threshold_sd: float = 4.0, sat_level: int = 250, iters: int = 5) -> GlossMap:
    lit = np.asarray(lit, dtype=np.float64)
    unlit = np.asarray(unlit, dtype=np.float64)
    L, U = _cells(lit, cell), _cells(unlit, cell)
    sat = _cells((lit >= sat_level).astype(np.float64), cell)
    with np.errstate(divide="ignore", invalid="ignore"):
        lq = np.where((U >= min_unlit) & (L - U > 0), np.log((L - U) / U), np.nan)
    gh, gw = lq.shape
    yy, xx = np.mgrid[0:gh, 0:gw]
    X, Y = (xx - gw / 2) / max(gw, 1), (yy - gh / 2) / max(gh, 1)
    A = _poly_terms(X, Y, order)
    ok = np.isfinite(lq) & (sat < 0.01)
    keep = ok.copy()
    coef = np.zeros(A.shape[-1])
    sd = float("nan")
    for _ in range(iters):
        if not keep.any():
            break  # nothing left to fit: keep the previous coefficients
        coef = np.linalg.lstsq(A[keep], lq[keep], rcond=None)[0]
        r = lq - A @ coef
        sd = float(1.4826 * np.median(np.abs(r[keep] - np.median(r[keep]))))
        if not math.isfinite(sd) or sd <= 0:
            break  # a perfect diffuse fit: nothing deviates from it
        keep = ok & (np.abs(r) <= 3.0 * sd)
    fit = A @ coef
    # sd 0 / non-finite (a constant log_q): every cell sits on the fit, so the index is 0, not inf/NaN
    idx = np.zeros_like(lq) if not math.isfinite(sd) or sd <= 0 else np.abs(lq - fit) / sd
    glossy = (np.nan_to_num(idx, nan=0.0) > threshold_sd) | (sat > 0.05) | ~np.isfinite(lq) & (U >= min_unlit)
    return GlossMap(cell, lq, fit, idx, sat, glossy, sd)


def score_mask(g: GlossMap, metal: np.ndarray, diffuse: np.ndarray) -> dict:
    """G-TOPO-LED-1: fraction of labelled cells classified correctly. Masks are per pixel (any shape that covers the
    image); a cell is labelled if at least 90 % of its pixels carry one label."""
    m, d = _cells(metal.astype(np.float64), g.cell), _cells(diffuse.astype(np.float64), g.cell)
    m = m[:g.glossy.shape[0], :g.glossy.shape[1]] >= 0.9
    d = d[:g.glossy.shape[0], :g.glossy.shape[1]] >= 0.9
    right = (g.glossy & m).sum() + (~g.glossy & d).sum()
    n = int(m.sum() + d.sum())
    mc = float((g.glossy & m).sum() / max(1, m.sum()))
    dc = float((~g.glossy & d).sum() / max(1, d.sum()))
    # Each class must reach the threshold on its own: diffuse cells usually outnumber metal ones, so overall accuracy
    # alone would let a map that calls everything diffuse pass.
    return {"cells_metal": int(m.sum()), "cells_diffuse": int(d.sum()), "metal_correct": mc, "diffuse_correct": dc,
            "accuracy": float(right / max(1, n)), "threshold": 0.95,
            "pass": bool(m.sum() > 0 and d.sum() > 0 and mc >= 0.95 and dc >= 0.95)}
