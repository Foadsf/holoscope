"""G-SCALE-1 judge: truth rulers in a photo, measured with the plane model the app recorded in it (docs/GATES.md).

    python -m holoscope.gates.scale photo.png truth.json [--out result.json] [--step 2]

``truth.json`` lists the rulers in the photo: ``{"rulers": [{"name", "p0", "p1", "half_width", "pitch_px",
"pitch_mm", "min_depth"?}], "truth": "...", "truth_uncertainty": "..."}``, where p0-p1 is a line through the ticks
(holoscope.calib.ruler_ticks). Every pair of ticks at least 300 px apart with both ends in the central 80 % of the
field is an interval; its measured length (plane model from the photo's iTXt metadata, so whatever correction the app
applies is included) must be within max(0.5 %, 1 object pixel) of its truth length. Intervals are split by axis
(the image axis they mostly follow); the gate needs both axes covered.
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
    return PlaneModel(pm["k1"], pm["k2"], pm["cx"], pm["cy"], pm["norm"], pm["f"], list(pm["down"]), pm["height_mm"])


def judge(gray: np.ndarray, meta: dict, truth: dict, step: int = 1) -> dict[str, Any]:
    found = [ruler_ticks(gray, s["p0"], s["p1"], s["half_width"], s["pitch_px"], s["pitch_mm"], s.get("name", ""),
                         min_depth=s.get("min_depth", 0.25)) for s in truth["rulers"]]
    return judge_rulers(found, meta, gray.shape, step)


def judge_rulers(found: list, meta: dict, shape: tuple[int, int], step: int = 1) -> dict[str, Any]:
    h, w = shape[:2]
    model = model_from_meta(meta)
    x0, x1 = (1 - CENTRAL) / 2 * w, (1 + CENTRAL) / 2 * w
    y0, y1 = (1 - CENTRAL) / 2 * h, (1 + CENTRAL) / 2 * h
    rows, rulers = [], []
    for r in found:
        rulers.append({"name": r.name, "ticks": len(r.index), "span_mm": float((r.index[-1] - r.index[0]) * r.pitch_mm),
                       "pitch_px": r.meta.get("pitch_px")})
        inside = (r.points[:, 0] >= x0) & (r.points[:, 0] <= x1) & (r.points[:, 1] >= y0) & (r.points[:, 1] <= y1)
        q = model.to_plane(r.points)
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
                meas = float(math.hypot(*(q[j] - q[i])))
                mmpx = 0.5 * (sum(model.mm_per_px(*r.points[i])) / 2 + sum(model.mm_per_px(*r.points[j])) / 2)
                tol = max(REL_TOL, mmpx / true)
                rows.append({"ruler": r.name, "axis": "x" if abs(d[0]) >= abs(d[1]) else "y", "px": px,
                             "true_mm": true, "measured_mm": meas, "rel_error": meas / true - 1, "tolerance": tol})
    out: dict[str, Any] = {"schema": "holoscope.gate/1", "gate": "G-SCALE-1", "rulers": rulers,
                           "scale_source": meta.get("scale_source"), "tilt_deg": meta.get("tilt_deg"),
                           "plane_model": model.to_dict(), "intervals": len(rows)}
    for axis in ("x", "y"):
        a = [r for r in rows if r["axis"] == axis]
        if not a:
            out[axis] = {"intervals": 0, "verdict": "NO TRUTH"}
            continue
        e = np.array([r["rel_error"] for r in a])
        worst = max(a, key=lambda r: abs(r["rel_error"]) / r["tolerance"])
        out[axis] = {"intervals": len(a), "max_abs_rel_error": float(np.abs(e).max()), "rms_rel_error": float(
            np.sqrt((e ** 2).mean())), "worst": worst, "within_tolerance": int(sum(
                abs(r["rel_error"]) <= r["tolerance"] for r in a)),
            "verdict": "PASS" if all(abs(r["rel_error"]) <= r["tolerance"] for r in a) else "FAIL"}
    calibrated = meta.get("scale_source") == "ruler_calibration"
    both = all(out[a]["verdict"] in ("PASS", "FAIL") for a in ("x", "y"))
    out["blocked_by"] = ([] if calibrated else ["not_calibrated"]) + ([] if both else ["axis_without_truth"])
    out["verdict"] = ("PASS" if both and calibrated and all(out[a]["verdict"] == "PASS" for a in ("x", "y"))
                      else "FAIL")
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("photo", type=Path)
    ap.add_argument("truth", type=Path)
    ap.add_argument("--out", type=Path)
    ap.add_argument("--step", type=int, default=1, help="use every n-th tick as an interval start")
    a = ap.parse_args(argv)
    img, _, text = read_png(a.photo)
    meta = json.loads(text["holoscope"])
    truth = json.loads(a.truth.read_text(encoding="utf-8"))
    res = judge(luma(img), meta, truth, a.step)
    res["input"] = {"photo": a.photo.name, "truth": a.truth.name, "truth_note": truth.get("truth"),
                    "truth_uncertainty": truth.get("truth_uncertainty")}
    text_out = json.dumps(res, indent=1, default=float)
    if a.out:
        a.out.write_text(text_out + "\n", encoding="utf-8", newline="\n")
    summary = {k: res[k] for k in ("verdict", "blocked_by", "intervals")}
    summary.update({ax: {k: v for k, v in res[ax].items() if k != "worst"} for ax in ("x", "y")})
    print(json.dumps(summary, indent=1, default=float))
    return 0 if res["verdict"] == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
