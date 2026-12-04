"""Evaluation of the topography gates (docs/gates/TOPO.md) and G-HEIGHT (docs/GATES.md).

`twin_dff` runs G-TOPO-TWIN-1 on a rendered stack. Its result carries `sim3d_twin: true` and `source: twin` and is
never a phone measurement. The phone evaluations read real stacks and write `source: phone`.
"""
from __future__ import annotations

from typing import Callable

import numpy as np

from . import dff as D
from .surface import cell_grid, depth_mm, fit_plane, robust_std, tile_focus_check
from .synth import ThinLensCamera, render_stack, step_scene


def _erode(mask: np.ndarray, r: int) -> np.ndarray:
    m = mask.copy()
    for _ in range(r):
        p = np.pad(m, 1, constant_values=False)
        m = p[1:-1, 1:-1] & p[:-2, 1:-1] & p[2:, 1:-1] & p[1:-1, :-2] & p[1:-1, 2:]
    return m


def twin_dff(run: Callable = D.run_native, seed: int = 0, slices_per_dof: float = 8.0,
             params: D.DffParams = D.DffParams()) -> dict:
    """G-TOPO-TWIN-1 on the step scene: tilted plane at ~105 mm with 2.0 and 0.5 mm blocks and a blank patch."""
    cam = ThinLensCamera()
    sc = step_scene(cam=cam, seed=seed)
    h, w = sc.z_m.shape
    d_true = 1.0 / sc.z_m
    dof = cam.dof_d(float(np.median(d_true)))
    step = dof / slices_per_dof
    lo, hi = float(d_true.min()) - 1.0 * dof, float(d_true.max()) + 1.0 * dof  # the centroid window needs ~0.8 DOF
    lo = max(lo, 0.0)
    hi = min(hi, 10.0)  # the camera focuses no closer than 10 D
    focus = np.arange(lo, hi + 1e-9, step)
    rng = np.random.default_rng(seed + 100)
    slices, _applied = render_stack(sc.z_m, sc.albedo, focus, cam, rng)
    scale = D.breathing_scale(focus, cam.f_m)  # the estimator's own thin-lens model, not the renderer's numbers
    if params.fit_half == D.DffParams().fit_half:
        params = D.DffParams(**{**params.__dict__, "fit_half": D.window_half(focus, dof)})
    res = run(slices, focus, scale=scale, params=params)
    z, sz = depth_mm(res)
    X, Y = cell_grid(res, w, h)
    true_z = 1000.0 * sc.z_m[Y, X]
    margin = int(np.ceil(0.5 * cam.blur_diameter_px(sc.z_m, focus[0]).max())) + params.window_r + 2
    inner = (X >= margin) & (X < w - margin) & (Y >= margin) & (Y < h - margin)
    textured = inner & ~_dilate(sc.blank, margin)[Y, X]
    base = _erode(sc.base, margin)[Y, X] & textured
    blank = _erode(sc.blank, margin)[Y, X]
    edge_free = textured & (base | np.any([_erode(m, margin)[Y, X] for m, _ in sc.blocks], axis=0))
    valid = res.valid
    tol_dof_mm = 0.1 * dof * float(np.median(sc.z_m)) ** 2 * 1000.0

    plane = fit_plane(X.astype(float), Y.astype(float), z, base & valid)
    steps = []
    for m, hgt in sc.blocks:
        top = _erode(m, margin)[Y, X] & valid
        meas = float(np.median(plane(X[top], Y[top]) - z[top])) if top.any() else float("nan")
        tol = max(0.10 * hgt * 1000.0, tol_dof_mm)
        steps.append({"truth_mm": hgt * 1000.0, "measured_mm": meas, "tolerance_mm": tol, "cells": int(top.sum()),
                      "pass": bool(np.isfinite(meas) and abs(meas - hgt * 1000.0) <= tol)})
    flat_rms = plane.rms
    frac = float((valid & edge_free).sum() / max(1, edge_free.sum()))
    e = (z - true_z) / sz
    calib = robust_std(e[valid & edge_free])
    aif = tile_focus_check(res.aif, slices)
    out = {
        "gate": "G-TOPO-TWIN-1", "source": "twin", "sim3d_twin": True, "renderer": "holoscope.topo.synth",
        "slices": len(focus), "fit_half": params.fit_half, "focus_d": [float(f) for f in focus], "dof_d": dof, "tolerance_dof_mm": tol_dof_mm,
        "steps": steps,
        "flat_rms_mm": flat_rms, "flat_pass": bool(flat_rms <= tol_dof_mm),
        "reported_fraction": frac, "reported_pass": bool(frac >= 0.80),
        "sigma_calibration_robust_std": calib, "sigma_pass": bool(0.5 <= calib <= 2.0),
        "blank_cells": int(blank.sum()), "blank_reported": int((blank & valid).sum()),
        "median_abs_error_mm": float(np.median(np.abs(z - true_z)[valid & edge_free])),
        "aif": {"pass": aif["pass"], "textured_tiles": aif["textured_tiles"]},
    }
    out["pass"] = bool(all(s["pass"] for s in steps) and out["flat_pass"] and out["reported_pass"]
                       and out["sigma_pass"])
    return out


def _dilate(mask: np.ndarray, r: int) -> np.ndarray:
    return ~_erode(~mask, r)
