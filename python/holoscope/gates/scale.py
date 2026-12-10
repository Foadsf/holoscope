"""G-SCALE-1 judge: truth rulers in a photo, measured with the plane model the app recorded in it (docs/GATES.md).

    python -m holoscope.gates.scale photo.png truth.json [--out result.json] [--step 2]

``truth.json`` lists the rulers in the photo: ``{"rulers": [{"name", "role"?, "p0", "p1", "half_width", "pitch_px",
"pitch_mm", "min_depth"?}], "card_rel_uncertainty"?, "card_abs_uncertainty"?, "truth": "...",
"truth_uncertainty": "..."}``, where p0-p1 is a line through the ticks (holoscope.calib.ruler_ticks) and role is
"fit" (used for the calibration) or "validate" (held out). card_abs_uncertainty (k = 2, relative) is the card's
absolute scale uncertainty and enters every interval's budget.

Every pair of ticks at least 300 px apart with both ends in the central 80 % of the field is an interval; its endpoints
are positions from local line fits over +-3 mm of ticks, and its measured length (plane model from the photo's iTXt
metadata, so whatever correction the app applies is included) must be within max(0.5 %, 1 object pixel) of its truth
length. An interval whose truth uncertainty (k = 2) exceeds a third of that is not evaluated. Intervals are split by
axis (the image axis they mostly follow); the gate needs both axes covered. With held-out rulers the verdict uses only
them, and the fit rulers are reported apart. The scale-free pitch ratios between rulers are reported apart as well.
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path
from typing import Any

import numpy as np

from ..calib import luma, ruler_ticks
from ..measure import PlaneModel
from ..pngio import read_png

MIN_PX = 300.0
CENTRAL = 0.8
REL_TOL = 0.005


def model_from_meta(meta: dict) -> PlaneModel:
    pm = meta.get("plane_model")
    if not pm:
        raise ValueError("the photo has no plane_model metadata (app older than the scale PR?)")
    return PlaneModel.from_dict(pm)


WINDOW_MM = 3.0
CALIBRATED = ("ruler_calibration", "image_calibration")


def judge(gray: np.ndarray, meta: dict, truth: dict, step: int = 1, model: PlaneModel | None = None) -> dict[str, Any]:
    found = [ruler_ticks(gray, s["p0"], s["p1"], s["half_width"], s["pitch_px"], s["pitch_mm"], s.get("name", ""),
                         min_depth=s.get("min_depth", 0.25)) for s in truth["rulers"]]
    roles = {s.get("name", ""): s.get("role", "") for s in truth["rulers"]}
    return judge_rulers(found, meta, gray.shape, step, roles=roles, model=model,
                        card_rel=float(truth.get("card_rel_uncertainty", 0.0)),
                        card_abs=float(truth.get("card_abs_uncertainty", 0.0)))


def local_positions(q: np.ndarray, s: np.ndarray, window: float) -> tuple[np.ndarray, np.ndarray, float]:
    """Each tick's plane position from a straight-line fit over the ticks within ``window`` (mm of truth) of it, its
    1-sigma along the ruler, and the per-tick scatter sigma it comes from (residuals of all local fits, with the
    fits' degrees of freedom). Positions come from fitted lines, never from single ticks (docs/GATES.md)."""
    n = len(s)
    out = np.empty_like(q)
    lev = np.empty(n)
    res, dof = [], 0
    for i in range(n):
        m = np.abs(s - s[i]) <= window + 1e-9
        if m.sum() < 3:
            m = np.argsort(np.abs(s - s[i]))[:3]
        ss, qq = s[m], q[m]
        A = np.stack([np.ones_like(ss), ss - s[i]], 1)
        coef, *_ = np.linalg.lstsq(A, qq, rcond=None)
        out[i] = coef[0]
        r = qq - A @ coef
        u = coef[1] / math.hypot(*coef[1])
        res.append(r @ u)
        dof += len(ss) - 2
        c = ss - ss.mean()
        lev[i] = 1.0 / len(ss) + (s[i] - ss.mean()) ** 2 / max(float(c @ c), 1e-12)
    rr = np.concatenate(res)
    sigma = float(np.sqrt((rr @ rr) / max(dof, 1)))
    return out, sigma * np.sqrt(lev), sigma


def fitted_pitch(model: PlaneModel, r) -> tuple[float, float]:
    """A ruler's pitch on the plane (mm per tick) from one straight, evenly spaced line through all its ticks, and its
    1-sigma from the residual scatter (card shape included, so it is a conservative figure)."""
    q = model.to_plane(r.points)
    s = r.index.astype(float)
    sc, qc = s - s.mean(), q - q.mean(0)
    b = (sc @ qc) / (sc @ sc)
    u = b / math.hypot(*b)
    res = qc - sc[:, None] * b
    along = res @ u
    dof = max(len(s) - 2, 1)
    sig = math.sqrt(float(along @ along) / dof / float(sc @ sc))
    return float(math.hypot(*b)), sig


def pitch_ratios(found: list, roles: dict, model: PlaneModel) -> list[dict[str, Any]]:
    """Scale-free consistency of the card's features: (pitch_v / pitch_f) / (nominal_v / nominal_f) - 1 for every
    held-out ruler v against every fit ruler f, with its k = 2 uncertainty from the two pitch fits."""
    fits = [r for r in found if roles.get(r.name) == "fit"]
    vals = [r for r in found if roles.get(r.name) == "validate"]
    out = []
    for v in vals:
        pv, sv = fitted_pitch(model, v)
        for f in fits:
            pf, sf = fitted_pitch(model, f)
            ratio = (pv / pf) / (v.pitch_mm / f.pitch_mm)
            out.append({"ruler": v.name, "against": f.name, "nominal_ratio": v.pitch_mm / f.pitch_mm,
                        "measured_ratio": pv / pf, "rel_deviation": ratio - 1.0,
                        "u_rel_k2": 2.0 * math.hypot(sv / pv, sf / pf)})
    return out


def judge_rulers(found: list, meta: dict, shape: tuple[int, int], step: int = 1, roles: dict | None = None,
                 model: PlaneModel | None = None, card_rel: float = 0.0, card_abs: float = 0.0,
                 window_mm: float = WINDOW_MM) -> dict[str, Any]:
    """Intervals of at least 300 px between tick positions taken from local line fits, measured with the photo's
    plane model (or ``model``). Each interval carries its truth uncertainty U (k = 2: the two endpoints' fitted
    positions; ``card_rel``, the card's relative scale uncertainty between features; ``card_abs``, the uncertainty of
    the card's absolute scale, which its only reference, the owner's flatbed scan, cannot separate from the scanner's
    own); an interval with U above a third of its tolerance is not evaluated (docs/GATES.md). Rulers with role "fit"
    were used to calibrate and are reported apart; when any ruler has role "validate", the verdict uses only those
    (hold-out by feature). ``relative`` holds the scale-free results, apart from the verdict: each held-out ruler's
    fitted pitch against each fit ruler's, divided by the ratio of their nominal pitches (for the inch ruler against
    the mm ruler: the print's consistency with 25.4 mm per inch). The absolute scale cancels in these ratios."""
    roles = roles or {}
    h, w = shape[:2]
    model = model or model_from_meta(meta)
    x0, x1 = (1 - CENTRAL) / 2 * w, (1 + CENTRAL) / 2 * w
    y0, y1 = (1 - CENTRAL) / 2 * h, (1 + CENTRAL) / 2 * h
    rows, rulers = [], []
    for r in found:
        role = roles.get(r.name, "")
        s = r.index * r.pitch_mm
        q = model.to_plane(r.points)
        qf, sd, sigma = local_positions(q, s, window_mm)
        rulers.append({"name": r.name, "role": role, "ticks": len(r.index),
                       "span_mm": float((r.index[-1] - r.index[0]) * r.pitch_mm), "pitch_px": r.meta.get("pitch_px"),
                       "tick_sigma_um": 1000 * sigma})
        inside = (r.points[:, 0] >= x0) & (r.points[:, 0] <= x1) & (r.points[:, 1] >= y0) & (r.points[:, 1] <= y1)
        n = len(r.index)
        for i in range(0, n, step):
            for j in range(i + 1, n):
                if not (inside[i] and inside[j]):
                    continue
                d = r.points[j] - r.points[i]
                px = float(math.hypot(*d))
                if px < MIN_PX:
                    continue
                true = float((r.index[j] - r.index[i]) * r.pitch_mm)
                meas = float(math.hypot(*(qf[j] - qf[i])))
                mmpx = 0.5 * (sum(model.mm_per_px(*r.points[i])) / 2 + sum(model.mm_per_px(*r.points[j])) / 2)
                tol = max(REL_TOL, mmpx / true)
                u_rel = math.hypot(2.0 * math.hypot(sd[i], sd[j]) / true, card_rel, card_abs)
                rows.append({"ruler": r.name, "role": role, "axis": "x" if abs(d[0]) >= abs(d[1]) else "y",
                             "px": px, "true_mm": true, "measured_mm": meas, "rel_error": meas / true - 1,
                             "tolerance": tol, "truth_u_rel_k2": u_rel, "evaluable": u_rel <= tol / 3.0})
    holdout = any(v == "validate" for v in roles.values())
    basis = "validate" if holdout else ""
    out: dict[str, Any] = {"schema": "holoscope.gate/1", "gate": "G-SCALE-1", "rulers": rulers,
                           "scale_source": meta.get("scale_source"), "tilt_deg": meta.get("tilt_deg"),
                           "plane_model": model.to_dict(), "intervals": len(rows), "window_mm": window_mm,
                           "card_rel_uncertainty": card_rel, "card_abs_uncertainty": card_abs,
                           "verdict_basis": ("hold-out by feature: rulers with role 'validate'" if holdout
                                             else "all rulers (no hold-out)")}

    def summary(a: list[dict]) -> dict[str, Any]:
        if not a:
            return {"intervals": 0, "verdict": "NO TRUTH"}
        ev = [r for r in a if r["evaluable"]]
        res: dict[str, Any] = {"intervals": len(a), "evaluable": len(ev),
                               "span_mm": max(r["true_mm"] for r in a),
                               "rulers": sorted({r["ruler"] for r in a})}
        if not ev:
            res["verdict"] = "UNMEASURED"
            res["reason"] = "truth uncertainty above a third of the tolerance on every interval"
            return res
        e = np.array([r["rel_error"] for r in ev])
        worst = max(ev, key=lambda r: abs(r["rel_error"]) / r["tolerance"])
        res.update({"max_abs_rel_error": float(np.abs(e).max()), "rms_rel_error": float(np.sqrt((e ** 2).mean())),
                    "mean_rel_error": float(e.mean()), "worst": worst,
                    "within_tolerance": int(sum(abs(r["rel_error"]) <= r["tolerance"] for r in ev)),
                    "verdict": "PASS" if all(abs(r["rel_error"]) <= r["tolerance"] for r in ev) else "FAIL"})
        return res

    for axis in ("x", "y"):
        out[axis] = summary([r for r in rows if r["axis"] == axis and (not holdout or r["role"] == basis)])
        if holdout:
            out["fit_" + axis] = summary([r for r in rows if r["axis"] == axis and r["role"] == "fit"])
    out["relative"] = pitch_ratios(found, roles, model)
    calibrated = meta.get("scale_source") in CALIBRATED
    both = all(out[a]["verdict"] in ("PASS", "FAIL") for a in ("x", "y"))
    out["blocked_by"] = ([] if calibrated else ["not_calibrated"]) + ([] if both else ["axis_without_truth"])
    if any(out[a]["verdict"] in ("UNMEASURED", "NO TRUTH") for a in ("x", "y")):
        # an axis that was not measured is unmeasured, not failed (docs/MEASURE.md)
        out["verdict"] = "UNMEASURED"
    else:
        out["verdict"] = ("PASS" if both and calibrated and all(out[a]["verdict"] == "PASS" for a in ("x", "y"))
                          else "FAIL")
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("photo", type=Path)
    ap.add_argument("truth", type=Path)
    ap.add_argument("--out", type=Path)
    ap.add_argument("--step", type=int, default=1, help="use every n-th tick as an interval start")
    ap.add_argument("--model", type=Path, help="plane model JSON to use instead of the photo's (an offline check, "
                                                "never gate evidence: the gate measures with what the app applied)")
    a = ap.parse_args(argv)
    img, _, text = read_png(a.photo)
    meta = json.loads(text["holoscope"])
    truth = json.loads(a.truth.read_text(encoding="utf-8"))
    model = PlaneModel.from_dict(json.loads(a.model.read_text(encoding="utf-8"))) if a.model else None
    res = judge(luma(img), meta, truth, a.step, model=model)
    if model is not None:
        res["verdict"] = "OFFLINE"
        res["blocked_by"] = res["blocked_by"] + ["offline_model"]
    res["input"] = {"photo": a.photo.name, "truth": a.truth.name, "truth_note": truth.get("truth"),
                    "truth_uncertainty": truth.get("truth_uncertainty"), "model": a.model.name if a.model else None}
    text_out = json.dumps(res, indent=1, default=float)
    if a.out:
        a.out.write_text(text_out + "\n", encoding="utf-8", newline="\n")
    summary = {k: res[k] for k in ("verdict", "blocked_by", "intervals", "verdict_basis")}
    summary.update({ax: {k: v for k, v in res[ax].items() if k != "worst"}
                    for ax in ("x", "y", "fit_x", "fit_y") if ax in res})
    summary["relative"] = res["relative"]
    print(json.dumps(summary, indent=1, default=float))
    return 0 if res["verdict"] == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
