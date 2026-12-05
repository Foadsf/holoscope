"""G-LIGHT judges (docs/gates/CAPTURE.md): per-source detectability, one flash emitter or two, position repeatability
and frame tagging, on lit and unlit frames of the bench scene.

    detectability(lit, unlit_before, unlit_after) -> {"snr", "region", ...}
    emitter_verdict(highlights_a, highlights_b, diff_a, diff_b) -> {"verdict": "one" | "two" | "undecided", ...}
    position_repeatability(positions_mm) -> {"pass", "std_lateral_mm", "std_axial_mm"}
"""
from __future__ import annotations

import math
from typing import Any

import numpy as np

SNR_USABLE = 5.0
SNR_EMITTER = 10.0


def _central(shape: tuple[int, int], frac: float = 0.8) -> tuple[slice, slice]:
    h, w = shape
    my, mx = int(h * (1 - frac) / 2), int(w * (1 - frac) / 2)
    return slice(my, h - my), slice(mx, w - mx)


def pair_differences(lit: list[np.ndarray], before: list[np.ndarray], after: list[np.ndarray]) -> np.ndarray:
    """Each lit frame minus the mean of its two unlit neighbours: (N, h, w) float64."""
    return np.stack([np.asarray(a, np.float64) - 0.5 * (np.asarray(b, np.float64) + np.asarray(c, np.float64))
                     for a, b, c in zip(lit, before, after)])


def detectability(diffs: np.ndarray, top: float = 0.01) -> dict[str, Any]:
    """SNR of a source from N pair differences: region from the first half, measured on the second half."""
    n = diffs.shape[0]
    if n < 4:
        return {"snr": math.nan, "why": "fewer than 4 pairs"}
    a, b = diffs[: n // 2], diffs[n // 2:]
    ys, xs = _central(diffs.shape[1:])
    mean_a = a.mean(axis=0)[ys, xs]
    thr = np.quantile(mean_a, 1 - top)
    region = np.zeros(diffs.shape[1:], dtype=bool)
    region[ys, xs] = mean_a >= thr
    per_pair = b[:, region].mean(axis=1)         # region mean of each held-out pair
    m = float(per_pair.mean())
    se = float(per_pair.std(ddof=1) / math.sqrt(len(per_pair))) if len(per_pair) > 1 else math.nan
    snr = m / se if se > 0 else (math.inf if m > 0 else math.nan)
    return {"snr": snr, "signal_dn": m, "stderr_dn": se, "pairs": n, "region_pixels": int(region.sum()),
            "region": region, "usable": bool(snr >= SNR_USABLE)}


def highlight_centroid(diff: np.ndarray, mask: np.ndarray | None = None) -> tuple[float, float]:
    """Intensity-weighted centroid (x, y) of the difference above half its maximum (within mask)."""
    d = np.asarray(diff, np.float64)
    if mask is not None:
        d = np.where(mask, d, 0.0)
    keep = d >= 0.5 * d.max()
    w = np.where(keep, d, 0.0)
    yy, xx = np.mgrid[0:d.shape[0], 0:d.shape[1]]
    s = w.sum()
    return (float((w * xx).sum() / s), float((w * yy).sum() / s)) if s > 0 else (math.nan, math.nan)


def emitter_verdict(ha: list[tuple[float, float]], hb: list[tuple[float, float]], diff_a: np.ndarray,
                    diff_b: np.ndarray, snr_a: float, snr_b: float) -> dict[str, Any]:
    """G-LIGHT-1: two emitters if the highlight means differ by > max(3 x the larger spread, 1 px); one if within it
    and the mean difference images correlate at r >= 0.98; else undecided. Both nodes need SNR >= 10."""
    A, B = np.asarray(ha, np.float64), np.asarray(hb, np.float64)
    sep = float(np.hypot(*(A.mean(axis=0) - B.mean(axis=0))))
    spread = float(max(np.hypot(*A.std(axis=0, ddof=1)), np.hypot(*B.std(axis=0, ddof=1))))
    limit = max(3 * spread, 1.0)
    da, db = np.asarray(diff_a, np.float64), np.asarray(diff_b, np.float64)
    lit = (da >= 0.1 * da.max()) | (db >= 0.1 * db.max())   # where either source lights the scene
    x, y = da[lit], db[lit]
    r = float(np.corrcoef(x, y)[0, 1]) if x.std() > 0 and y.std() > 0 else math.nan
    out = {"separation_px": sep, "spread_px": spread, "limit_px": limit, "image_r": r, "snr": [snr_a, snr_b]}
    if not (snr_a >= SNR_EMITTER and snr_b >= SNR_EMITTER):
        out.update(verdict="undecided", why="a node is below SNR 10")
    elif sep > limit:
        out.update(verdict="two")
    elif r >= 0.98:
        out.update(verdict="one")
    else:
        out.update(verdict="undecided", why="highlights coincide but the images differ")
    out["pass"] = out["verdict"] in ("one", "two")
    return out


def position_repeatability(positions_mm: list[tuple[float, float, float]], lateral_max: float = 0.5,
                           axial_max: float = 1.0, n_required: int = 5) -> dict[str, Any]:
    """G-LIGHT-3 on camera-frame positions (x, y across the optical axis, z along it)."""
    p = np.asarray(positions_mm, np.float64)
    if p.shape[0] < n_required:
        return {"pass": False, "why": f"{p.shape[0]} of {n_required} calibrations"}
    sx, sy, sz = (float(v) for v in p.std(axis=0, ddof=1))
    return {"mean_mm": p.mean(axis=0).tolist(), "std_x_mm": sx, "std_y_mm": sy, "std_z_mm": sz,
            "pass": bool(max(sx, sy) <= lateral_max and sz <= axial_max)}


def direction_repeatability(directions: list, sigmas_deg: list[float], prior_direction=None,
                            sigma_max: float = 0.5, std_max: float = 0.5, prior_max: float = 10.0,
                            n_required: int = 5) -> dict[str, Any]:
    """G-LIGHT-3b: (a) every capture's propagated 1 sigma <= sigma_max deg, (b) the angular standard deviation of the
    unit directions about their normalised mean <= std_max deg over n_required captures, (c) the mean within
    prior_max deg of the prior direction (published dimensions; a sanity check, never the answer)."""
    d = np.asarray(directions, np.float64)
    if d.ndim != 2 or d.shape[0] < n_required:
        got = 0 if d.ndim != 2 else d.shape[0]
        return {"pass": False, "verdict": "UNMEASURED", "why": f"{got} of {n_required} captures"}
    d = d / np.linalg.norm(d, axis=1, keepdims=True)
    m = d.sum(axis=0)
    m /= np.linalg.norm(m)
    ang = np.degrees(np.arccos(np.clip(d @ m, -1, 1)))
    std = float(math.sqrt((ang ** 2).sum() / (len(ang) - 1)))
    out: dict[str, Any] = {"mean_direction": m.tolist(), "angles_from_mean_deg": ang.tolist(), "std_deg": std,
                           "sigmas_deg": [float(s) for s in sigmas_deg], "sigma_max": sigma_max, "std_max": std_max}
    a = all(float(s) <= sigma_max for s in sigmas_deg) and len(sigmas_deg) == len(d)
    b = std <= std_max
    if prior_direction is None:
        c, out["prior_why"] = False, "no prior direction given"
    else:
        p = np.asarray(prior_direction, np.float64)
        out["prior_angle_deg"] = float(np.degrees(np.arccos(np.clip(m @ (p / np.linalg.norm(p)), -1, 1))))
        c = out["prior_angle_deg"] <= prior_max
    out.update(a_sigma=a, b_repeat=b, c_prior=c)
    out["pass"] = bool(a and b and c)
    out["verdict"] = "PASS" if out["pass"] else "FAIL"
    return out


def tagging_agreement(tags: list[bool], measured: list[bool], skip_after_switch: bool = True) -> dict[str, Any]:
    """G-LIGHT-4: fraction of frames whose app tag matches the measured class (the frame after a switch excluded)."""
    ok = n = 0
    for i, (t, m) in enumerate(zip(tags, measured)):
        if skip_after_switch and i > 0 and tags[i - 1] != t:
            continue
        n += 1
        ok += t == m
    frac = ok / n if n else math.nan
    return {"frames_judged": n, "agree": ok, "fraction": frac, "pass": bool(n >= 90 and frac >= 0.99)}
