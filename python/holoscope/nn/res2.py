"""G-NN-RES-2 (docs/gates/NN.md): learned super-resolution against kernel regression on one blade-edge burst.

R = min(f10, Nyquist of the image's own grid) in object lp/mm (G-RES). R_1 is one frame of the same burst through
the same pipeline without the multi-frame merge (kernel regression of that frame alone), capped at the sensor
grid's Nyquist. (a) R_model >= 1.05 R_baseline, R_model >= 1.25 R_1 and R_model > L_s; (b) ESF overshoot and
undershoot <= baseline + 5 % of the edge contrast; (c) flat-region noise <= 1.25 x baseline (difference of two
disjoint bursts).
"""
from __future__ import annotations

import math

import numpy as np

from ..gates import sfr
from . import baselines, pipeline


def gray(rgb: np.ndarray) -> np.ndarray:
    return rgb.mean(axis=0)


def resolution(img: np.ndarray, roi: tuple[slice, slice], pitch_mm: float, grid_nyquist_cyc_px: float) -> dict:
    res = sfr.esfr(img[roi])  # the shared ISO 12233 e-SFR module (python/holoscope/gates/sfr.py)
    f10 = res["f10"]
    # f10 is NaN when the MTF never falls to 0.10 (G-RES: R is then the grid's Nyquist); min() would keep the NaN
    r = (min(f10, grid_nyquist_cyc_px) if math.isfinite(f10) else grid_nyquist_cyc_px) / pitch_mm
    e = np.asarray(res["esf"], dtype=np.float64)
    n = max(4, len(e) // 8)
    lo, hi = sorted([e[:n].mean(), e[-n:].mean()])
    c = max(hi - lo, 1e-9)
    return {"f10_cyc_px": f10, "mtf50_cyc_px": res["mtf50"], "R_lp_mm": r,
            "overshoot": float((e.max() - hi) / c), "undershoot": float((lo - e.min()) / c)}


BASELINES = {"kr_smooth": (0.9, 1.2), "kr_sharp": (0.5, 0.7)}  # (sigma green, sigma red/blue), docs/gates/NN.md


def evaluate(model: pipeline.Model, burst: np.ndarray, edge_roi_2x: tuple[slice, slice], sensor_pitch_mm: float,
             L_s_lp_mm: float, flat_bursts: tuple[np.ndarray, np.ndarray] | None = None,
             flat_roi_2x: tuple[slice, slice] | None = None) -> dict:
    """The model must pass every criterion against both baseline settings."""
    shifts = baselines.estimate_shifts(burst)
    _, learned = pipeline.super_resolve(model, burst, shifts)
    one = baselines.kr_sr(burst[:1], np.zeros((1, 2)))
    p2 = sensor_pitch_mm / 2
    rl = resolution(gray(learned.image), edge_roi_2x, p2, 0.5)
    r1 = resolution(gray(one), edge_roi_2x, p2, 0.25)  # one frame: capped at the sensor grid's Nyquist
    res = {"gate": "G-NN-RES-2", "model": learned.nn_model, "nn_model_sha256": learned.nn_model_sha256,
           "shifts_px": shifts.tolist(), "model_out": rl, "single_frame": r1, "L_s_lp_mm": L_s_lp_mm,
           "baselines": {}}
    flat = None
    if flat_bursts is not None and flat_roi_2x is not None:
        sa, sb = (baselines.estimate_shifts(fb) for fb in flat_bursts)
        _, la = pipeline.super_resolve(model, flat_bursts[0], sa)
        _, lb = pipeline.super_resolve(model, flat_bursts[1], sb)
        res["noise_model_dn"] = float(np.std(gray(la.image - lb.image)[flat_roi_2x]) / np.sqrt(2))
        flat = (sa, sb)
    pa = pb = pc = True
    for name, (sg, srb) in BASELINES.items():
        base = baselines.kr_sr(burst, shifts, sigma_g=sg, sigma_rb=srb)
        rb = resolution(gray(base), edge_roi_2x, p2, 0.5)
        a = (rl["R_lp_mm"] >= 1.05 * rb["R_lp_mm"] and rl["R_lp_mm"] >= 1.25 * r1["R_lp_mm"]
             and rl["R_lp_mm"] > L_s_lp_mm)
        b = rl["overshoot"] <= rb["overshoot"] + 0.05 and rl["undershoot"] <= rb["undershoot"] + 0.05
        entry = dict(rb, pass_a=bool(a), pass_b=bool(b))
        if flat is not None:
            ba = baselines.kr_sr(flat_bursts[0], flat[0], sigma_g=sg, sigma_rb=srb)
            bb = baselines.kr_sr(flat_bursts[1], flat[1], sigma_g=sg, sigma_rb=srb)
            nb = float(np.std(gray(ba - bb)[flat_roi_2x]) / np.sqrt(2))
            entry["noise_dn"] = nb
            entry["pass_c"] = bool(res["noise_model_dn"] <= 1.25 * nb)
            pc &= entry["pass_c"]
        res["baselines"][name] = entry
        pa &= a
        pb &= b
    res["pass_a"], res["pass_b"] = bool(pa), bool(pb)
    if flat is not None:
        res["pass_c"] = bool(pc)
    res["pass"] = bool(pa and pb and (pc if flat is not None else True))
    return res