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
from topo_phone import load_stack, luma  # noqa: E402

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


def focus_curves(paths: list[Path], res: dict, tag: str) -> np.ndarray:
    p = res[tag]["params"]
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


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("stack_a", type=Path)
    ap.add_argument("stack_b", type=Path)
    ap.add_argument("pair_out", type=Path)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--skip-curves", action="store_true")
    a = ap.parse_args()
    res = json.loads((a.pair_out / "results.json").read_text())
    pa, fa, ma = load_stack(a.stack_a)
    pb, fb, mb = load_stack(a.stack_b)
    if not np.allclose(fa, fb):
        raise SystemExit("the two stacks request different focus distances")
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
