"""Separate the cause of a failed G-TOPO-DFF-1 pair: inter-stack geometry, lens landing (breathing), flicker and
illumination, multi-peak focus curves and sigma calibration. The checks and their criteria are fixed in
docs/evidence/G-TOPO-DFF-1/2026-12-04-bench/cause/PLAN.md before this runs.

    python python/tools/topo_dff_cause.py STACK_A STACK_B PAIR_OUT --out OUT_DIR

PAIR_OUT is topo_phone.py's output for the pair (results.json with s1 = STACK_A, s2 = STACK_B, and the depth_d,
sigma_d and flags arrays). OpenCV is used here (a tool), never in the package.
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from holoscope.topo import dff as D  # noqa: E402
from topo_phone import kept_slices, load_stack, luma  # noqa: E402

CRIT = (cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 200, 1e-7)


def rsd(x: np.ndarray) -> float:
    x = np.asarray(x, float)
    x = x[np.isfinite(x)]
    return float(1.4826 * np.median(np.abs(x - np.median(x)))) if x.size else float("nan")


def small(path: Path, red: int) -> np.ndarray:
    return cv2.resize(luma(path), None, fx=1 / red, fy=1 / red, interpolation=cv2.INTER_AREA).astype(np.float32)


def ecc(a: np.ndarray, b: np.ndarray, red: int) -> dict:
    """Similarity of b against a (as topo_phone.register_chain): scale, and the translation of the image centre in
    full-resolution px."""
    w = np.eye(2, 3, dtype=np.float32)
    try:
        cc, w = cv2.findTransformECC(a, b, w, cv2.MOTION_AFFINE, CRIT, None, 5)
    except cv2.error:
        return {"scale": float("nan"), "tx": float("nan"), "ty": float("nan"), "cc": float("nan")}
    M = w.astype(np.float64)
    h, wd = a.shape
    c = np.array([(wd - 1) / 2, (h - 1) / 2])
    t = M[:, :2] @ c + M[:, 2] - c
    return {"scale": math.sqrt(abs(np.linalg.det(M[:, :2]))), "tx": float(t[0] * red), "ty": float(t[1] * red),
            "cc": float(cc)}


def check_geometry_and_lens(pa: list[Path], pb: list[Path], fd: np.ndarray, res: dict, ref: int) -> dict:
    red = max(1, cv2.imread(str(pa[0]), cv2.IMREAD_GRAYSCALE).shape[1] // 1000)
    rows = []
    for i, (a, b) in enumerate(zip(pa, pb)):
        sa, sb = small(a, red), small(b, red)
        full = ecc(sa, sb, red)
        h2 = sa.shape[1] // 2
        left = ecc(np.ascontiguousarray(sa[:, :h2]), np.ascontiguousarray(sb[:, :h2]), red)
        right = ecc(np.ascontiguousarray(sa[:, h2:]), np.ascontiguousarray(sb[:, h2:]), red)
        rows.append({"slice": i, "focus_d": float(fd[i]), "full": full, "left_scale": left["scale"],
                     "right_scale": right["scale"]})
    m = np.array([r["full"]["scale"] for r in rows])
    half = np.array([(r["left_scale"] - r["right_scale"]) / 2 for r in rows])
    sig_m = rsd(half)
    slopes = []
    resid_d = {}
    for tag in ("s1", "s2"):
        s = np.asarray(res[tag]["scale_measured"])
        f = np.asarray(res[tag]["focus_d"])
        k, c0 = np.polyfit(f, s, 1)
        slopes.append(k)
        resid_d[tag] = rsd((s - (k * f + c0)) / k)
    slope = float(np.mean(slopes))
    dd = (m - 1.0) / slope
    n = int(np.isfinite(m).sum())
    g = rows[ref]["full"]
    geo = {"ref_slice": ref, "tx_px": g["tx"], "ty_px": g["ty"], "scale": g["scale"], "cc": g["cc"],
           "implicates_misregistration": bool(math.hypot(g["tx"], g["ty"]) >= 1.0 or abs(g["scale"] - 1) >= 2.5e-4)}
    lens = {"slope_scale_per_d": slope, "slopes": slopes, "sigma_m": sig_m,
            "m_median": float(np.nanmedian(m)), "m_robust_sd": rsd(m),
            "dd_median_d": float(np.nanmedian(dd)), "dd_robust_sd_d": rsd(dd),
            "within_stack_residual_d": resid_d,
            "implicates_lens": bool(rsd(m) > 3 * sig_m or abs(np.nanmedian(m) - 1) > 3 * sig_m / math.sqrt(max(n, 1))),
            "per_slice": [{"slice": r["slice"], "focus_d": r["focus_d"], "m": r["full"]["scale"],
                           "dd_d": float(x), "tx_px": r["full"]["tx"], "ty_px": r["full"]["ty"], "cc": r["full"]["cc"],
                           "m_left": r["left_scale"], "m_right": r["right_scale"]} for r, x in zip(rows, dd)]}
    return {"geometry": geo, "lens": lens}


def t_sensor(stack: Path, prefix: str, n: int) -> np.ndarray:
    t = []
    for i in range(n):
        rep = json.loads((stack / f"report_{prefix}-{i:02d}.json").read_text())
        t.append(float(rep["image"]["t_sensor_ns"]))
    return np.array(t)


def check_illumination(pa: list[Path], pb: list[Path], sa: Path, sb: Path, pre_a: str, pre_b: str) -> dict:
    ma = np.array([float(luma(p).mean()) for p in pa])
    mb = np.array([float(luma(p).mean()) for p in pb])
    r = mb / ma
    out = {"mean_a": ma.tolist(), "mean_b": mb.tolist(), "ratio_robust_sd": rsd(r), "ratio_median": float(np.median(r))}
    corr = {}
    for tag, mm, st, pre in (("a", ma, sa, pre_a), ("b", mb, sb, pre_b)):
        t = t_sensor(st, pre, len(mm))
        ph = 2 * np.pi * np.mod(t, 10e6) / 10e6
        k = np.arange(len(mm))
        det = mm - np.polyval(np.polyfit(k, mm, 2), k)
        cs, cc = float(np.corrcoef(det, np.sin(ph))[0, 1]), float(np.corrcoef(det, np.cos(ph))[0, 1])
        X = np.stack([np.sin(ph), np.cos(ph), np.ones_like(ph)], 1)
        beta, *_ = np.linalg.lstsq(X, det, rcond=None)
        R = float(np.sqrt(max(0.0, 1 - np.sum((det - X @ beta) ** 2) / np.sum((det - det.mean()) ** 2))))
        corr[tag] = {"r_sin": cs, "r_cos": cc, "R_phase": R, "detrended_rsd_rel": rsd(det / mm.mean()),
                     "max_neighbour_step_rel": float(np.max(np.abs(np.diff(mm)) / mm[:-1]))}
    out["phase"] = corr
    out["implicates_illumination"] = bool(rsd(r) > 0.005 or any(max(abs(c["r_sin"]), abs(c["r_cos"])) >= 0.5
                                                                for c in corr.values()))
    return out


def focus_curves(paths: list[Path], res: dict, tag: str, scale=None, shift=None) -> np.ndarray:
    p = res[tag]["params"]
    if scale is None:
        scale, shift = res[tag]["scale_measured"], res[tag]["shift_px"]
    cur = None
    for k, path in enumerate(paths):
        a = luma(path)
        if cur is None:
            h, w = a.shape
            gh, gw = -(-h // p["stride"]), -(-w // p["stride"])
            cy, cx = D.cell_centres(gh, p["stride"], h), D.cell_centres(gw, p["stride"], w)
            cur = np.empty((len(paths), gh, gw), np.float32)
        ml = D.warp(D.modified_laplacian(a), float(scale[k]), float(shift[k][0]), float(shift[k][1]))
        cur[k] = D._box(ml, p["window_r"])[np.ix_(cy, cx)].astype(np.float32)
    return cur


def dominant(cur: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Per cell: True if its focus curve has one dominant peak (PLAN.md, check 3); and whether it had any local max."""
    n = cur.shape[0]
    pad = np.concatenate([cur[:1], cur, cur[-1:]], 0)
    sm = (pad[:-2] + pad[1:-1] + pad[2:]) / 3.0
    base = sm.min(0)
    inner = sm[1:-1]
    lm = (inner > sm[:-2]) & (inner > sm[2:])
    vals = np.where(lm, inner, -np.inf)
    k1 = vals.argmax(0)
    p1 = vals.max(0)
    idx = np.arange(1, n - 1)[:, None, None]
    far = np.abs(idx - (k1 + 1)[None]) >= 3
    p2 = np.where(lm & far, inner, -np.inf).max(0)
    has = np.isfinite(p1)
    dom = has & (~np.isfinite(p2) | ((p1 - base) >= 2 * (p2 - base)))
    return dom, has


def subset_stats(m: np.ndarray, d1, d2, s1, s2) -> dict:
    z1, z2 = 1000.0 / d1[m], 1000.0 / d2[m]
    dz, dd = z2 - z1, d2[m] - d1[m]
    return {"cells": int(m.sum()), "rms_dz_mm": float(np.sqrt(np.mean(dz ** 2))) if m.any() else float("nan"),
            "median_abs_dz_mm": float(np.median(np.abs(dz))) if m.any() else float("nan"),
            "frac_abs_dd_gt_0p5": float(np.mean(np.abs(dd) > 0.5)) if m.any() else float("nan"),
            "norm_rsd_pair": rsd(dd / np.sqrt(s1[m] ** 2 + s2[m] ** 2)),
            "norm_rsd_single": rsd(dd / s1[m]),
            "gate_pass": None}


def direct_register(paths: list[Path], ref: int, chained_scale, chained_shift) -> tuple[np.ndarray, np.ndarray, dict]:
    """PLAN2 check 1: every slice registered straight to the reference (template = reference, input = slice), the
    transform expressed as in topo_phone.register_chain (reference -> slice, about the image centre, full-res px). A
    slice whose ECC fails or correlates below 0.9 keeps its chained transform."""
    red = max(1, cv2.imread(str(paths[0]), cv2.IMREAD_GRAYSCALE).shape[1] // 1000)
    sm = [small(p, red) for p in paths]
    h, w = sm[ref].shape
    c = np.array([(w - 1) / 2, (h - 1) / 2])
    scale, shift, kept, ccs = [], [], [], []
    for i, s in enumerate(sm):
        if i == ref:
            scale.append(1.0), shift.append((0.0, 0.0)), ccs.append(1.0)
            continue
        W = np.eye(2, 3, dtype=np.float32)
        try:
            cc, W = cv2.findTransformECC(sm[ref], s, W, cv2.MOTION_AFFINE, CRIT, None, 5)
        except cv2.error:
            cc = float("nan")
        ccs.append(float(cc))
        if not np.isfinite(cc) or cc < 0.9:
            kept.append(i)
            scale.append(float(chained_scale[i])), shift.append(tuple(chained_shift[i]))
            continue
        M = W.astype(np.float64)
        scale.append(math.sqrt(abs(np.linalg.det(M[:, :2]))))
        t = M[:, :2] @ c + M[:, 2] - c
        shift.append((float(t[0] * red), float(t[1] * red)))
    return np.array(scale), np.array(shift), {"kept_chained": kept, "cc": ccs}


def round2(a: argparse.Namespace, res: dict, pa: list[Path], pb: list[Path], fa) -> dict:
    out = {"plan": "docs/evidence/G-TOPO-DFF-1/2026-12-04-bench/cause/PLAN2.md"}
    ref = len(fa) // 2
    # check 1: direct registration, depth recomputed, single-peak mask recomputed
    maps, doms, regs = {}, {}, {}
    for tag, paths in (("s1", pa), ("s2", pb)):
        sc, sh, info = direct_register(paths, ref, res[tag]["scale_measured"], res[tag]["shift_px"])
        dsh = sh - np.asarray(res[tag]["shift_px"])
        regs[tag] = {"kept_chained": info["kept_chained"], "cc_min": float(np.nanmin(info["cc"])),
                     "direct_minus_chained_shift_rms_px": float(np.sqrt(np.mean(np.sum(dsh ** 2, 1)))),
                     "direct_minus_chained_shift_max_px": float(np.max(np.hypot(dsh[:, 0], dsh[:, 1]))),
                     "direct_minus_chained_scale_rms": float(np.sqrt(np.mean((sc - np.asarray(
                         res[tag]["scale_measured"])) ** 2)))}
        print(tag, "registered", json.dumps(regs[tag]), flush=True)
        r = D.run_native((luma(q) for q in paths), fa, scale=sc, shift=[tuple(s) for s in sh],
                         params=D.DffParams(**res[tag]["params"]))
        maps[tag] = r
        doms[tag], _ = dominant(focus_curves(paths, res, tag, sc, sh))
    d1, d2 = maps["s1"].depth_d, maps["s2"].depth_d
    s1, s2 = maps["s1"].sigma_d, maps["s2"].sigma_d
    both = (maps["s1"].flags == 1) & (maps["s2"].flags == 1)
    Dm = both & doms["s1"] & doms["s2"]
    st = {"D": subset_stats(Dm, d1, d2, s1, s2), "all": subset_stats(both, d1, d2, s1, s2)}
    st["single_peak_fraction"] = float(Dm.sum() / max(both.sum(), 1))
    st["registration"] = regs
    st["registration_is_a_cause"] = bool(st["D"]["rms_dz_mm"] <= 0.49)
    # control: the same path with the chained transforms must reproduce the first round (same library, same mask)
    ctrl = {}
    for tag, paths in (("s1", pa), ("s2", pb)):
        ctrl[tag] = D.run_native((luma(q) for q in paths), fa, scale=res[tag]["scale_measured"],
                                 shift=[tuple(s) for s in res[tag]["shift_px"]],
                                 params=D.DffParams(**res[tag]["params"]))
    cb = (ctrl["s1"].flags == 1) & (ctrl["s2"].flags == 1)
    cdom = np.load(a.first_round / "dominant_both.npy")
    st["control_chained"] = {"D": subset_stats(cb & cdom, ctrl["s1"].depth_d, ctrl["s2"].depth_d, ctrl["s1"].sigma_d,
                                               ctrl["s2"].sigma_d),
                             "depth_identical_to_first_round": bool(
                                 np.array_equal(np.nan_to_num(ctrl["s1"].depth_d),
                                                np.nan_to_num(np.load(a.pair_out / "depth_d_s1.npy"))))}
    out["direct_registration"] = st
    print("check 1", json.dumps(st), flush=True)
    # check 2: empirical sigma on the first-round depths, checkerboard split of 32 x 32-cell blocks
    e1, e2 = np.load(a.pair_out / "depth_d_s1.npy"), np.load(a.pair_out / "depth_d_s2.npy")
    q1, q2 = np.load(a.pair_out / "sigma_d_s1.npy"), np.load(a.pair_out / "sigma_d_s2.npy")
    f1, f2 = np.load(a.pair_out / "flags_s1.npy"), np.load(a.pair_out / "flags_s2.npy")
    valid = (f1 == 1) & (f2 == 1)
    dom = np.load(a.first_round / "dominant_both.npy")
    D0 = valid & dom
    ii, jj = np.indices(valid.shape)
    half = ((ii // 32) + (jj // 32)) % 2 == 0
    dd = e2 - e1
    sp = np.sqrt(q1 ** 2 + q2 ** 2)
    res2 = {}
    for name in ("A", "B"):
        rows = []
        for fit, test in ((half, ~half), (~half, half)):
            mf = D0 & fit
            if name == "A":
                k = rsd(dd[mf] / sp[mf])
                sig = k * sp
                par = {"k": k}
            else:
                s = rsd(dd[mf])
                sig = np.full(dd.shape, s)  # sqrt(2 (s/sqrt2)^2) = s
                par = {"s_d": s}
            rows.append({**par, "test_norm_rsd_D": rsd(dd[D0 & test] / sig[D0 & test]),
                         "test_norm_rsd_all_valid": rsd(dd[valid & test] / sig[valid & test])})
        res2[name] = {"folds": rows, "calibrated": bool(all(0.5 <= r["test_norm_rsd_D"] <= 2.0 for r in rows))}
    res2["A"]["k_all_D"] = rsd(dd[D0] / sp[D0])
    res2["B"]["s_d_all_D"] = rsd(dd[D0])
    out["empirical_sigma"] = res2
    print("check 2", json.dumps(res2), flush=True)
    return out


K_DFF1B = 3.80  # G-TOPO-DFF-1b (c): sigma = k * sigma_fit, fixed from the first pair (cause/PLAN2.md check 2, model A)


def score_dff1b(pa: list[Path], pb: list[Path], res: dict, pair_out: Path) -> dict:
    """G-TOPO-DFF-1b as written in docs/gates/TOPO.md: AMBIGUOUS cells (no single dominant peak, decided in each stack
    on its own) carry no height; coverage, RMS and calibration over the cells reported in both stacks."""
    d1, d2 = np.load(pair_out / "depth_d_s1.npy"), np.load(pair_out / "depth_d_s2.npy")
    s1, s2 = np.load(pair_out / "sigma_d_s1.npy"), np.load(pair_out / "sigma_d_s2.npy")
    f1, f2 = np.load(pair_out / "flags_s1.npy"), np.load(pair_out / "flags_s2.npy")
    dom1, _ = dominant(focus_curves(pa, res, "s1"))
    dom2, _ = dominant(focus_curves(pb, res, "s2"))
    valid = (f1 == 1) & (f2 == 1)
    rep = valid & dom1 & dom2
    dz = 1000.0 / d2[rep] - 1000.0 / d1[rep]
    dd = d2[rep] - d1[rep]
    norm = rsd(dd / (K_DFF1B * np.sqrt(s1[rep] ** 2 + s2[rep] ** 2)))
    cov = float(rep.sum() / max(valid.sum(), 1))
    rms = float(np.sqrt(np.mean(dz ** 2))) if rep.any() else float("nan")
    out = {"gate": "G-TOPO-DFF-1b", "k": K_DFF1B, "cells_valid_both": int(valid.sum()), "cells_reported_both": int(
        rep.sum()), "coverage": cov, "rms_dz_mm": rms, "median_abs_dz_mm": float(np.median(np.abs(dz))),
           "median_dd_d": float(np.median(dd)), "frac_abs_dd_gt_0p5": float(np.mean(np.abs(dd) > 0.5)),
           "norm_rsd_k": norm, "norm_rsd_fit_sigma": rsd(dd / np.sqrt(s1[rep] ** 2 + s2[rep] ** 2)),
           "pass_a": cov >= 0.30, "pass_b": rms <= 0.49, "pass_c": 0.5 <= norm <= 2.0}
    out["pass"] = bool(out["pass_a"] and out["pass_b"] and out["pass_c"])
    out["_reported_both"] = rep
    return out


def measured_focus(res: dict, tag: str) -> dict:
    """PLAN3.md check 1, version J: each slice's diopter from its breathing, D_i = (s_i - c) / k, with k and c fitted
    over the stack's own slices (so the stack's mean landing stays its mean request)."""
    f = np.asarray(res[tag]["focus_d"], float)
    s = np.asarray(res[tag]["scale_measured"], float)
    k, c = np.polyfit(f, s, 1)
    d = (s - c) / k
    step = np.diff(d)
    return {"k": float(k), "c": float(c), "focus_meas_d": d, "focus_req_d": f, "jitter_rms_d": float(np.std(d - f)),
            "monotonic": bool(np.all(step * np.sign(f[-1] - f[0]) > 0))}


def lighting(stack: Path, paths: list[Path], meta: dict) -> dict:
    """PLAN3.md check 2: torch, exposure, ISO, luma mean and p99 (8-bit DN, median over slices), reported focus."""
    reps = sorted(stack.glob("report_*.json"))
    p = [json.loads(r.read_text()) for r in reps]
    mean, p99 = [], []
    for q in paths:
        a = luma(q)
        mean.append(float(a.mean()))
        p99.append(float(np.percentile(a, 99)))
    req = np.array([float(r["params"]["focus_d"]) for r in p])
    got = np.array([float(r["image"]["focus_diopters"]) for r in p])
    return {"torch": sorted({str(r["params"].get("torch")) for r in p}),
            "exposure_us": sorted({r["params"].get("exposure_us") for r in p}),
            "iso": sorted({r["params"].get("iso") for r in p}), "luma_mean_dn": float(np.median(mean)),
            "luma_p99_dn": float(np.median(p99)), "luma_mean_range_dn": [min(mean), max(mean)],
            "reported_minus_requested_focus_d": {"median": float(np.median(got - req)),
                                                 "max_abs": float(np.max(np.abs(got - req)))},
            "capture_s": meta.get("capture_s")}


def round3(a: argparse.Namespace, res: dict, pa: list[Path], pb: list[Path], fa, ma: dict, mb: dict) -> dict:
    out = {"plan": "docs/evidence/G-TOPO-DFF-1/2026-12-04-bench/cause/PLAN3.md"}
    d1, d2 = np.load(a.pair_out / "depth_d_s1.npy"), np.load(a.pair_out / "depth_d_s2.npy")
    f1, f2 = np.load(a.pair_out / "flags_s1.npy"), np.load(a.pair_out / "flags_s2.npy")
    curves = {"s1": focus_curves(pa, res, "s1"), "s2": focus_curves(pb, res, "s2")}
    dom = {t: dominant(c)[0] for t, c in curves.items()}
    valid = (f1 == 1) & (f2 == 1)
    cells = valid & dom["s1"] & dom["s2"]
    # check 1
    mf = {t: measured_focus(res, t) for t in ("s1", "s2")}
    out["measured_focus"] = {t: {k: (v.tolist() if isinstance(v, np.ndarray) else v) for k, v in m.items()}
                             for t, m in mf.items()}
    print("measured focus", {t: (m["k"], m["jitter_rms_d"], m["monotonic"]) for t, m in mf.items()}, flush=True)
    if not (mf["s1"]["monotonic"] and mf["s2"]["monotonic"]):
        out["check1"] = "not run: measured focus not monotonic"
    else:
        new = {}
        for tag, paths in (("s1", pa), ("s2", pb)):
            new[tag] = D.run_native((luma(q) for q in paths), mf[tag]["focus_meas_d"].tolist(),
                                    scale=res[tag]["scale_measured"], shift=[tuple(s) for s in res[tag]["shift_px"]],
                                    params=D.DffParams(**res[tag]["params"]))
        n1, n2 = new["s1"].depth_d, new["s2"].depth_d
        z = (lambda d: 1000.0 / d)
        dz_old = (z(d2) - z(d1))[cells]
        corr = ((z(n2) - z(d2)) - (z(n1) - z(d1)))[cells]
        ok = np.isfinite(corr)
        rms_old = float(np.sqrt(np.mean(dz_old ** 2)))
        sig_l = float(np.sqrt(np.mean(corr[ok] ** 2)))
        dz_new = dz_old + corr
        rms_new = float(np.sqrt(np.mean(dz_new[ok] ** 2)))
        # J+O: stack b's diopters shifted by the cross-stack landing offset (reported, not scored)
        print("cross-stack magnification ...", flush=True)
        lens = check_geometry_and_lens(pa, pb, np.asarray(fa), res, len(fa) // 2)["lens"]
        off = float(lens["dd_median_d"])
        nb = D.run_native((luma(q) for q in pb), (mf["s2"]["focus_meas_d"] + off).tolist(),
                          scale=res["s2"]["scale_measured"], shift=[tuple(s) for s in res["s2"]["shift_px"]],
                          params=D.DffParams(**res["s2"]["params"]))
        dz_jo = (z(nb.depth_d) - z(n1))[cells]
        okj = np.isfinite(dz_jo)
        out["check1"] = {
            "cells": int(cells.sum()), "cells_finite_after": int(ok.sum()),
            "new_flags_valid_fraction_of_cells": [float((new["s1"].flags[cells] == 1).mean()),
                                                  float((new["s2"].flags[cells] == 1).mean())],
            "rms_old_mm": rms_old, "sigma_L_pred_mm": sig_l,
            "rms_new_if_independent_mm": float(np.sqrt(max(rms_old ** 2 - sig_l ** 2, 0.0))),
            "rms_new_mm": rms_new, "median_abs_dz_new_mm": float(np.median(np.abs(dz_new[ok]))),
            "median_dz_old_mm": float(np.median(dz_old)), "median_dz_new_mm": float(np.median(dz_new[ok])),
            "corr_dz_old_vs_landing": float(np.corrcoef(dz_old[ok], -corr[ok])[0, 1]),
            "J+O": {"offset_d": off, "rms_mm": float(np.sqrt(np.mean(dz_jo[okj] ** 2)))}}
        print("check 1", json.dumps(out["check1"]), flush=True)
    # check 2
    out["lighting"] = {"s1": lighting(a.stack_a, pa, ma), "s2": lighting(a.stack_b, pb, mb)}
    print("lighting", json.dumps(out["lighting"]), flush=True)
    a.out.mkdir(parents=True, exist_ok=True)
    for tag, f in (("s1", f1), ("s2", f2)):
        c = curves[tag].astype(np.float64)
        contrast = np.log(np.maximum(c.max(0), 1e-9) / np.maximum(c.min(0), 1e-9))
        np.savez_compressed(a.out / f"contrast_{tag}.npz", contrast=contrast.astype(np.float32), dominant=dom[tag],
                            valid=f == 1)
        out[f"contrast_{tag}"] = {"median_valid": float(np.median(contrast[f == 1])),
                                  "single_peak_share_valid": float(dom[tag][f == 1].mean())}
    return out


def combine3(first: Path, fresh: Path) -> dict:
    """PLAN3.md check 2 across the pairs: single-peak share in pooled contrast deciles."""
    st = {p: {t: np.load(p / f"contrast_{t}.npz") for t in ("s1", "s2")} for p in (first, fresh)}
    pooled = np.concatenate([st[p][t]["contrast"][st[p][t]["valid"]] for p in st for t in ("s1", "s2")])
    edges = np.quantile(pooled, np.linspace(0, 1, 11))
    rows, skipped = [], 0
    for i in range(10):
        lo, hi = edges[i], edges[i + 1]
        share, n = {}, {}
        for p in st:
            s, c = [], []
            for t in ("s1", "s2"):
                z = st[p][t]
                m = z["valid"] & (z["contrast"] >= lo) & ((z["contrast"] < hi) if i < 9 else (z["contrast"] <= hi))
                s.append(float(z["dominant"][m].mean()) if m.any() else float("nan"))
                c.append(int(m.sum()))
            share[p], n[p] = float(np.mean(s)), min(c)
        if min(n.values()) < 200:
            skipped += 1
            continue
        rows.append({"bin": i, "contrast": [float(lo), float(hi)], "share_first": share[first],
                     "share_fresh": share[fresh], "diff_pp": 100 * (share[fresh] - share[first]),
                     "cells_min": min(n.values())})
    med = float(np.median([abs(r["diff_pp"]) for r in rows])) if rows else float("nan")
    lower = all(float(np.median(st[fresh][t]["contrast"][st[fresh][t]["valid"]]))
                < float(np.median(st[first][t]["contrast"][st[first][t]["valid"]])) for t in ("s1", "s2"))
    return {"bins": rows, "bins_skipped": skipped, "median_abs_diff_pp": med, "fresh_contrast_lower_both": lower,
            "verdict": ("coverage tracks contrast" if lower and med <= 10 else
                        "contrast does not explain the drop" if med > 10 else "not met: contrast not lower")}


R3_EDGES = [0.2674, 0.3748, 0.4302, 0.4879, 0.5506, 0.6256, 0.7298, 0.8970, 1.1316, 1.3423]  # PLAN4.md, pair B
R3_SHARE = [0.0048, 0.0071, 0.0094, 0.0113, 0.0183, 0.0278, 0.0925, 0.3735, 0.6694, 0.5187]


def category4(ratio: float) -> str:
    return "floor-range" if ratio <= 0.6 else "contributes" if ratio <= 0.85 else (
        "ruled out" if ratio >= 0.9 else "inconclusive")


def round4_noise(p4: Path, s4: Path, p1: Path, s1: Path) -> dict:
    """PLAN4.md pair A: N = 4 against the N = 1 control, on each configuration's own reported cells and on the
    common cells."""
    r4, r1 = (json.loads((s / "dff1b.json").read_text()) for s in (s4, s1))
    m4, m1 = np.load(s4 / "reported_both.npy"), np.load(s1 / "reported_both.npy")
    common = m4 & m1

    def rms(p: Path, m: np.ndarray) -> float:
        d1, d2 = np.load(p / "depth_d_s1.npy"), np.load(p / "depth_d_s2.npy")
        dz = 1000.0 / d2[m] - 1000.0 / d1[m]
        return float(np.sqrt(np.mean(dz ** 2)))

    ratio = r4["rms_dz_mm"] / r1["rms_dz_mm"]
    ratio_c = rms(p4, common) / rms(p1, common)
    floor = ratio <= 0.6 and r4["coverage"] >= r1["coverage"] + 0.05
    verdict = ("noise is the floor" if floor else "noise contributes" if ratio <= 0.85 else
               "noise ruled out" if ratio >= 0.9 else "inconclusive")
    cat, cat_c = category4(ratio), category4(ratio_c)
    if cat != cat_c:
        verdict = f"inconclusive (own cells: {cat}, common cells: {cat_c})"
    return {"rms4_mm": r4["rms_dz_mm"], "rms1_mm": r1["rms_dz_mm"], "ratio": ratio, "coverage4": r4["coverage"],
            "coverage1": r1["coverage"], "common_cells": int(common.sum()), "rms4_common_mm": rms(p4, common),
            "rms1_common_mm": rms(p1, common), "ratio_common": ratio_c, "verdict": verdict}


def round4_light(pa: list[Path], pb: list[Path], res: dict, pair_out: Path) -> dict:
    """PLAN4.md pair B: single-peak share predicted from the pair's contrast with round 3's within-bin shares."""
    f1, f2 = np.load(pair_out / "flags_s1.npy"), np.load(pair_out / "flags_s2.npy")
    out, shares, preds, meds = {}, [], [], []
    for tag, paths, f in (("s1", pa, f1), ("s2", pb, f2)):
        c = focus_curves(paths, res, tag).astype(np.float64)
        dom, _ = dominant(c)
        con = np.log(np.maximum(c.max(0), 1e-9) / np.maximum(c.min(0), 1e-9))[f == 1]
        b = np.clip(np.searchsorted(np.array(R3_EDGES), con, side="right") - 1, 0, 9)
        pred = float(np.mean(np.array(R3_SHARE)[b]))
        share = float(dom[f == 1].mean())
        out[tag] = {"median_contrast": float(np.median(con)), "share": share, "predicted_share": pred,
                    "occupancy": np.bincount(b, minlength=10).tolist()}
        shares.append(share), preds.append(pred), meds.append(float(np.median(con)))
    share, pred = float(np.mean(shares)), float(np.mean(preds))
    up = all(m > 0.58 for m in meds)
    if up and abs(share - pred) <= 0.05:
        verdict = "link holds"
    elif (up and share <= 0.133 + 0.02) or abs(share - pred) > 0.10:
        verdict = "link fails"
    else:
        verdict = "inconclusive"
    out.update({"share": share, "predicted_share": pred, "median_contrast_above_fresh_both": up, "verdict": verdict})
    return out


def contrast_and_dominance(paths: list[Path], res: dict, tag: str, flags: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Per valid cell: ln(peak / min) of the focus curve, and whether it has one dominant peak."""
    c = focus_curves(paths, res, tag).astype(np.float64)
    dom, _ = dominant(c)
    con = np.log(np.maximum(c.max(0), 1e-9) / np.maximum(c.min(0), 1e-9))
    return con[flags == 1], dom[flags == 1]


def light_vs_baseline(base: list[tuple[np.ndarray, np.ndarray]], arm: list[tuple[np.ndarray, np.ndarray]]) -> dict:
    """PLAN4.md addendum and 2026-12-05-heldout/PLAN.md, pair B: the arm's single-peak share predicted from its own
    contrast with the baseline's deciles (pooled over its two stacks) and the baseline's within-bin shares (mean of its
    two stacks). Each element is one stack's (contrast, dominant) over its valid cells."""
    edges = np.percentile(np.concatenate([c for c, _ in base]), np.arange(0, 100, 10))

    def bins(c: np.ndarray) -> np.ndarray:
        return np.clip(np.searchsorted(edges, c, side="right") - 1, 0, 9)

    per = []
    for c, d in base:
        b = bins(c)
        per.append([float(d[b == k].mean()) if (b == k).any() else float("nan") for k in range(10)])
    share_bin = np.nanmean(np.array(per), 0)
    base_share = float(np.mean([d.mean() for _, d in base]))
    base_med = float(np.median(np.concatenate([c for c, _ in base])))
    out, shares, preds, meds = {}, [], [], []
    for tag, (c, d) in zip(("s1", "s2"), arm):
        b = bins(c)
        pred = float(np.mean(share_bin[b]))
        out[tag] = {"median_contrast": float(np.median(c)), "share": float(d.mean()), "predicted_share": pred,
                    "occupancy": np.bincount(b, minlength=10).tolist()}
        shares.append(float(d.mean())), preds.append(pred), meds.append(float(np.median(c)))
    share, pred = float(np.mean(shares)), float(np.mean(preds))
    up = all(m > base_med for m in meds)
    if up and abs(share - pred) <= 0.05:
        verdict = "link holds"
    elif (up and share <= base_share + 0.02) or abs(share - pred) > 0.10:
        verdict = "link fails"
    else:
        verdict = "inconclusive"
    out.update({"baseline_edges": edges.tolist(), "baseline_share_per_bin": share_bin.tolist(),
                "baseline_share": base_share, "baseline_median_contrast": base_med, "share": share,
                "predicted_share": pred, "median_contrast_above_baseline_both": up, "verdict": verdict})
    return out


def geometry_check(stacks: list[Path], max_deg: float = 0.5, max_px: float = 1.0) -> dict:
    """PLAN4.md addendum: the pair's geometry must hold. Gravity (the photo reports' accelerometer mean) of the first
    slice of the first stack against the last slice of the last stack, and each stack's middle slice registered to the
    first stack's."""
    def grav(stack: Path, which: int) -> np.ndarray:
        reps = sorted(stack.glob("report_*.json"))
        return np.asarray(json.loads(reps[which].read_text())["image"]["gravity"]["accel_device"], float)

    g0, g1 = grav(stacks[0], 0), grav(stacks[-1], -1)
    ang = math.degrees(math.acos(float(np.clip(g0 @ g1 / np.linalg.norm(g0) / np.linalg.norm(g1), -1, 1))))
    first, *_ = load_stack(stacks[0])
    ref = len(first) // 2
    red = max(1, cv2.imread(str(first[ref]), cv2.IMREAD_GRAYSCALE).shape[1] // 1000)
    a0 = small(first[ref], red)
    regs = []
    for s in stacks[1:]:
        p, *_ = load_stack(s)
        r = ecc(a0, small(p[ref], red), red)
        r["stack"] = s.name
        r["shift_px"] = math.hypot(r["tx"], r["ty"])
        regs.append(r)
    ok = ang <= max_deg and all(r["shift_px"] <= max_px for r in regs)
    return {"stacks": [s.name for s in stacks], "gravity_turn_deg": ang, "registration": regs,
            "max_deg": max_deg, "max_px": max_px, "geometry_held": bool(ok)}


def drift(sa: Path, sb: Path) -> dict:
    """round4_drift.md: stack b's slice i registered to stack a's slice i, against stack a's sensor time."""
    pa, _, ma = load_stack(sa)
    pb, _, mb = load_stack(sb)
    red = max(1, cv2.imread(str(pa[0]), cv2.IMREAD_GRAYSCALE).shape[1] // 1000)
    ta = np.array([float(e["t_sensor_ns"]) for e in kept_slices(pa, ma)]) * 1e-9  # the slices load_stack kept
    tb = np.array([float(e["t_sensor_ns"]) for e in kept_slices(pb, mb)]) * 1e-9
    rows = [ecc(small(a, red), small(b, red), red) for a, b in zip(pa, pb)]
    t = ta - ta[0]
    out = {"t_s": t.tolist(), "lag_s": (tb - ta).tolist(), "tx": [r["tx"] for r in rows],
           "ty": [r["ty"] for r in rows], "scale": [r["scale"] for r in rows]}

    def rank(x):
        return np.argsort(np.argsort(x)).astype(float)

    for name, v in (("shift", np.hypot(out["tx"], out["ty"])), ("scale", np.abs(np.array(out["scale"]) - 1))):
        rho = float(np.corrcoef(rank(v), rank(t))[0, 1])
        y = np.log(np.maximum(v, 1e-12))
        k, c = np.polyfit(t, y, 1)
        res = y - (k * t + c)
        r2 = float(1 - np.sum(res ** 2) / np.sum((y - y.mean()) ** 2))
        ac1 = float(np.corrcoef(res[:-1], res[1:])[0, 1])
        settling = rho <= -0.7 and r2 >= 0.6 and ac1 <= 0.5
        out[name] = {"spearman_rho": rho, "log_fit_r2": r2, "residual_lag1_ac": ac1,
                     "tau_s": float(-1 / k) if k < 0 else None, "first": float(v[0]), "last": float(v[-1]),
                     "verdict": "settling" if settling else "random walk" if abs(rho) < 0.3 else "mixed"}
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("stack_a", type=Path)
    ap.add_argument("stack_b", type=Path)
    ap.add_argument("pair_out", type=Path)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--skip-curves", action="store_true")
    ap.add_argument("--round2", action="store_true", help="PLAN2.md: direct registration and empirical sigma")
    ap.add_argument("--dff1b", action="store_true", help="score G-TOPO-DFF-1b on a (fresh) pair")
    ap.add_argument("--first-round", type=Path, help="first round's output (dominant_both.npy) for --round2")
    ap.add_argument("--round3", action="store_true", help="PLAN3.md: measured focus, lighting and contrast")
    ap.add_argument("--combine3", nargs=2, type=Path, metavar=("FIRST", "FRESH"),
                    help="PLAN3.md check 2 across two --round3 outputs (positional arguments ignored)")
    ap.add_argument("--round4-noise", nargs=4, type=Path, metavar=("N4_PAIR", "N4_SCORE", "N1_PAIR", "N1_SCORE"),
                    help="PLAN4.md pair A from --dff1b outputs (positional arguments ignored)")
    ap.add_argument("--round4-light", action="store_true", help="PLAN4.md pair B contrast prediction")
    ap.add_argument("--geometry", nargs="+", type=Path, metavar="STACK",
                    help="PLAN4.md geometry check over a pair's stacks in capture order (positional arguments ignored)")
    ap.add_argument("--drift", action="store_true", help="round4_drift.md: settling against random walk")
    ap.add_argument("--light-vs-baseline", nargs=3, type=Path, metavar=("BASE_A", "BASE_B", "BASE_PAIR_OUT"),
                    help="pair B (the positional stacks) against the baseline's contrast deciles")
    a = ap.parse_args()
    if a.drift:
        r = drift(a.stack_a, a.stack_b)
        a.out.mkdir(parents=True, exist_ok=True)
        (a.out / "drift.json").write_text(json.dumps(r, indent=1) + "\n")
        print(json.dumps({k: r[k] for k in ("shift", "scale")}, indent=1))
        print("lag s", min(r["lag_s"]), max(r["lag_s"]))
        return 0
    if a.geometry:
        r = geometry_check(a.geometry)
        a.out.mkdir(parents=True, exist_ok=True)
        (a.out / "geometry.json").write_text(json.dumps(r, indent=1) + "\n")
        print(json.dumps(r, indent=1))
        return 0
    if a.round4_noise:
        r = round4_noise(*a.round4_noise)
        a.out.mkdir(parents=True, exist_ok=True)
        (a.out / "noise.json").write_text(json.dumps(r, indent=1) + "\n")
        print(json.dumps(r, indent=1))
        return 0
    if a.combine3:
        r = combine3(*a.combine3)
        a.out.mkdir(parents=True, exist_ok=True)
        (a.out / "contrast.json").write_text(json.dumps(r, indent=1) + "\n")
        print(json.dumps(r, indent=1))
        return 0
    res = json.loads((a.pair_out / "results.json").read_text())
    pa, fa, ma = load_stack(a.stack_a)
    pb, fb, mb = load_stack(a.stack_b)
    if not np.allclose(fa, fb):
        raise SystemExit("the two stacks request different focus distances")
    if a.dff1b:
        a.out.mkdir(parents=True, exist_ok=True)
        r = score_dff1b(pa, pb, res, a.pair_out)
        np.save(a.out / "reported_both.npy", r.pop("_reported_both"))
        (a.out / "dff1b.json").write_text(json.dumps(r, indent=1) + "\n")
        print(json.dumps(r, indent=1))
        return 0
    if a.light_vs_baseline:
        ba, bb, bo = a.light_vs_baseline
        bres = json.loads((bo / "results.json").read_text())
        base = [contrast_and_dominance(load_stack(s)[0], bres, t, np.load(bo / f"flags_{t}.npy"))
                for s, t in ((ba, "s1"), (bb, "s2"))]
        arm = [contrast_and_dominance(p, res, t, np.load(a.pair_out / f"flags_{t}.npy"))
               for p, t in ((pa, "s1"), (pb, "s2"))]
        r = light_vs_baseline(base, arm)
        a.out.mkdir(parents=True, exist_ok=True)
        (a.out / "light.json").write_text(json.dumps(r, indent=1) + "\n")
        print(json.dumps(r, indent=1))
        return 0
    if a.round4_light:
        a.out.mkdir(parents=True, exist_ok=True)
        r = round4_light(pa, pb, res, a.pair_out)
        (a.out / "light.json").write_text(json.dumps(r, indent=1) + "\n")
        print(json.dumps(r, indent=1))
        return 0
    if a.round3:
        a.out.mkdir(parents=True, exist_ok=True)
        r3 = round3(a, res, pa, pb, fa, ma, mb)
        (a.out / "cause3.json").write_text(json.dumps(r3, indent=1) + "\n")
        return 0
    if a.round2:
        a.out.mkdir(parents=True, exist_ok=True)
        r2 = round2(a, res, pa, pb, fa)
        (a.out / "cause2.json").write_text(json.dumps(r2, indent=1) + "\n")
        return 0
    ref = len(fa) // 2
    out = {"plan": "docs/evidence/G-TOPO-DFF-1/2026-12-04-bench/cause/PLAN.md", "gate_rms_mm": 0.49,
           "gate_norm_band": [0.5, 2.0]}
    print("check 0 and 1: cross-stack registration ...", flush=True)
    out.update(check_geometry_and_lens(pa, pb, np.asarray(fa), res, ref))
    print(json.dumps({k: v for k, v in out["lens"].items() if k != "per_slice"}), json.dumps(out["geometry"]),
          flush=True)
    print("check 2: illumination ...", flush=True)
    pre_a, pre_b = res["s1"]["stack"]["prefix"], res["s2"]["stack"]["prefix"]
    out["illumination"] = check_illumination(pa, pb, a.stack_a, a.stack_b, pre_a, pre_b)
    print(json.dumps({k: v for k, v in out["illumination"].items() if not k.startswith("mean_")}), flush=True)
    if not a.skip_curves:
        print("check 3: focus curves ...", flush=True)
        d1, d2 = np.load(a.pair_out / "depth_d_s1.npy"), np.load(a.pair_out / "depth_d_s2.npy")
        s1, s2 = np.load(a.pair_out / "sigma_d_s1.npy"), np.load(a.pair_out / "sigma_d_s2.npy")
        f1, f2 = np.load(a.pair_out / "flags_s1.npy"), np.load(a.pair_out / "flags_s2.npy")
        dom1, has1 = dominant(focus_curves(pa, res, "s1"))
        dom2, has2 = dominant(focus_curves(pb, res, "s2"))
        both = (f1 == 1) & (f2 == 1)
        Dm, Rm = both & dom1 & dom2, both & ~(dom1 & dom2)
        st = {"D": subset_stats(Dm, d1, d2, s1, s2), "R": subset_stats(Rm, d1, d2, s1, s2),
              "all": subset_stats(both, d1, d2, s1, s2)}
        for v in st.values():
            v["gate_pass"] = bool(v["rms_dz_mm"] <= 0.49 and 0.5 <= v["norm_rsd_pair"] <= 2.0)
        st["dominant_fraction_valid"] = [float(dom1[both].mean()), float(dom2[both].mean())]
        st["no_local_max_valid"] = [int((~has1 & both).sum()), int((~has2 & both).sum())]
        st["fit_is_the_cause"] = bool(st["D"]["gate_pass"] and not st["R"]["gate_pass"])
        st["sigma_calibrated_in_D"] = bool(0.5 <= st["D"]["norm_rsd_pair"] <= 2.0)
        out["multipeak"] = st
        a.out.mkdir(parents=True, exist_ok=True)
        np.save(a.out / "dominant_both.npy", dom1 & dom2)
        print(json.dumps(st), flush=True)
    a.out.mkdir(parents=True, exist_ok=True)
    (a.out / "cause.json").write_text(json.dumps(out, indent=1) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
