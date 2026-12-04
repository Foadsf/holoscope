"""G-SCALE-2 judge: scale from the focus setting alone, against truth at a held-out setting (docs/GATES.md).

    python -m holoscope.gates.scale2 points.json [--out result.json]

``points.json``: ``{"points": [{"focus_d", "mm_per_px", "mm_per_px_u_rel_k2", "role": "calibrate" | "test",
"artefact"?, "source"?}], "card_rel_uncertainty"?, "card_abs_uncertainty"?, "card_abs_cancels"?}``. Each point is one
truth feature measured in focus at the focus setting the app's focus-peak search chose: its scale (object mm per image
px at the field centre, from truth lengths on the plane model) and that scale's own uncertainty (k = 2, relative: tick
scatter and the plane fit). The judge fits the scale-against-focus curve on the calibration points, a thin-lens form
mm_per_px = a + b / D (the magnification of an object at 1000 / D mm), and predicts each test point from its focus
setting alone.

A test passes within max(1.0 %, 0.2 DOF / u) (``tolerance``, from optics.py; 1.0 % on the SM-N950F). The gate needs
at least three calibration settings and at least one test setting not used in the calibration, and each test's
truth uncertainty (k = 2: its own, the calibration fit's, the card's local print error ``card_rel`` and the card's
absolute scale ``card_abs``) must be at most a third of the tolerance; otherwise it is UNMEASURED.

``card_abs_cancels`` drops only the global term ``card_abs``: a single multiplicative error in the card's scale
multiplies the calibration truth and the test truth alike, so the predicted scale and the test truth move together and
the relative error does not change. Local print errors, tick scatter and the fit stay in every budget. The flag is
refused unless every point names the same ``artefact`` (one physical card). With it, the gate proves that the scale
is predicted from focus relative to the card's own scale; the absolute accuracy stays bounded by ``card_abs``, which
the result reports beside every test.
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path
from typing import Any

import numpy as np

TOLERANCE = 0.010
MIN_CALIBRATION = 3


def fit_curve(d: np.ndarray, s: np.ndarray, u: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Weighted least squares of s = a + b / d; returns (coef, covariance) with weights from the k = 2 relative
    uncertainties."""
    A = np.stack([np.ones_like(d), 1.0 / d], 1)
    w = 1.0 / np.maximum(u * s / 2.0, 1e-15) ** 2
    Aw = A * w[:, None]
    cov = np.linalg.inv(A.T @ Aw)
    return cov @ (Aw.T @ s), cov


def judge(points: list[dict], tolerance: float = TOLERANCE, card_abs: float = 0.0,
          card_abs_cancels: bool = False, card_rel: float = 0.0) -> dict[str, Any]:
    cal = [p for p in points if p.get("role") == "calibrate"]
    tests = [p for p in points if p.get("role") == "test"]
    artefacts = sorted({str(p.get("artefact") or "") for p in cal + tests})
    if card_abs_cancels and (len(artefacts) != 1 or not artefacts[0]):
        raise ValueError("card_abs_cancels needs every calibration and test point from one named artefact; got "
                         + ", ".join(repr(a) for a in artefacts))
    settings = sorted({round(float(p["focus_d"]), 4) for p in cal})
    out: dict[str, Any] = {"schema": "holoscope.gate/1", "gate": "G-SCALE-2", "tolerance": tolerance,
                           "calibration_settings": settings, "tests": [], "card_rel_uncertainty": card_rel,
                           "card_abs_uncertainty": card_abs, "card_abs_cancels": bool(card_abs_cancels)}
    if card_abs_cancels:
        out["artefact"] = artefacts[0]
        out["scope"] = ("scale predicted from focus relative to the card's own scale; absolute accuracy bounded by "
                        f"the card's {card_abs:.2%} (k = 2)")
    held = [p for p in tests if round(float(p["focus_d"]), 4) not in settings]
    if len(settings) < MIN_CALIBRATION or not held:
        out["verdict"] = "UNMEASURED"
        out["reason"] = (f"needs truth at >= {MIN_CALIBRATION} calibration focus settings and >= 1 held-out test "
                         f"setting; got {len(settings)} and {len(held)}")
        return out
    d = np.array([float(p["focus_d"]) for p in cal])
    s = np.array([float(p["mm_per_px"]) for p in cal])
    u = np.hypot(np.array([float(p["mm_per_px_u_rel_k2"]) for p in cal]), card_rel)
    coef, cov = fit_curve(d, s, u)
    out["curve"] = {"a_mm_per_px": float(coef[0]), "b_mm_per_px_d": float(coef[1])}
    abs_term = 0.0 if card_abs_cancels else card_abs
    for p in held:
        D = float(p["focus_d"])
        g = np.array([1.0, 1.0 / D])
        pred = float(g @ coef)
        u_fit = 2.0 * math.sqrt(float(g @ cov @ g)) / pred
        u_rel = math.hypot(float(p["mm_per_px_u_rel_k2"]), card_rel, u_fit, abs_term)
        err = pred / float(p["mm_per_px"]) - 1.0
        row = {"focus_d": D, "predicted_mm_per_px": pred, "truth_mm_per_px": float(p["mm_per_px"]),
               "rel_error": err, "truth_u_rel_k2": u_rel, "evaluable": u_rel <= tolerance / 3.0,
               "relative_to_card_scale": bool(card_abs_cancels),
               "absolute_bound_k2": card_abs if card_abs_cancels else None, "source": p.get("source")}
        row["pass"] = bool(row["evaluable"] and abs(err) <= tolerance)
        out["tests"].append(row)
    ev = [t for t in out["tests"] if t["evaluable"]]
    if not ev:
        out["verdict"] = "UNMEASURED"
        out["reason"] = "every test's truth uncertainty exceeds a third of the tolerance"
    else:
        out["verdict"] = "PASS" if all(t["pass"] for t in ev) else "FAIL"
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("points", type=Path)
    ap.add_argument("--out", type=Path)
    a = ap.parse_args(argv)
    t = json.loads(a.points.read_text(encoding="utf-8"))
    try:
        res = judge(t["points"], float(t.get("tolerance", TOLERANCE)), float(t.get("card_abs_uncertainty", 0.0)),
                    bool(t.get("card_abs_cancels", False)), float(t.get("card_rel_uncertainty", 0.0)))
    except ValueError as e:
        print(f"refused: {e}", file=sys.stderr)
        return 2
    text = json.dumps(res, indent=1)
    if a.out:
        a.out.write_text(text + "\n", encoding="utf-8", newline="\n")
    print(text)
    for r in res["tests"]:
        line = f"{r['focus_d']:.2f} D: error {r['rel_error']:+.3%}, truth {r['truth_u_rel_k2']:.3%} (k = 2)"
        if r["relative_to_card_scale"]:
            line += f"; relative to the card's own scale, absolute bounded by {r['absolute_bound_k2']:.2%} (k = 2)"
        print(line)
    print(f"verdict: {res['verdict']}")
    return 0 if res["verdict"] == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
