"""G-CAM judges (docs/gates/CAPTURE.md): the telephoto measured through the bridge, and which camera resolves more.

The limiting resolution of an image is R = min(f10, Nyquist) of its blade-edge e-SFR (gates/sfr.py), in cycles per
pixel of its own grid, converted to object lp/mm with that image's measured scale (µm per pixel on the card):
R_lp_mm = R_cy_px / (um_per_px / 1000).

    python -m holoscope.gates.cam --wide wide.json --tele tele.json [--out result.json]

where each JSON holds what was measured for one camera at the bench position: ``{"camera": "0", "um_per_px": ...,
"scale_source": ..., "edges": [{"orientation": "v", "f10_cy_px": ..., "mtf50_cy_px": ...}], "focus_sweep":
{"focus_d": [...], "measure": [...]}, "in_focus_range": true|false|null}``. A quantity that could not be measured is
null with a ``why`` beside it.
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path
from typing import Any

import numpy as np

from .sfr import esfr

NYQUIST = 0.5
OUT_RESOLVE = 1.10


def limiting_resolution(f10_cy_px: float | None, um_per_px: float | None) -> float | None:
    """R in object lp/mm, or None when either input is unmeasured."""
    if f10_cy_px is None or um_per_px is None or not um_per_px > 0:
        return None
    f = NYQUIST if not math.isfinite(f10_cy_px) else min(f10_cy_px, NYQUIST)  # MTF never fell to 0.1: Nyquist caps
    return f / (um_per_px / 1000.0)


def edge_measure(img: np.ndarray, roi: tuple[int, int, int, int]) -> dict[str, Any]:
    """e-SFR of one blade ROI: f10 and MTF50 (cy/px) and the edge's orientation ("v" near vertical, "h")."""
    r = esfr(img, roi)
    return {"orientation": "h" if r["transposed"] else "v", "f10_cy_px": r["f10"], "mtf50_cy_px": r["mtf50"],
            "angle_deg": r["angle_deg"], "contrast": r["contrast"]}


def sweep_peak(focus_d: list[float], measure: list[float]) -> dict[str, Any]:
    """Sharpest focus of a sweep: the best step, refined by a parabola through it and its neighbours."""
    d, m = np.asarray(focus_d, dtype=np.float64), np.asarray(measure, dtype=np.float64)
    if d.size < 3 or not np.isfinite(m).any():
        return {"peak_d": None, "why": "fewer than 3 measured focus steps"}
    k = int(np.nanargmax(m))
    if k == 0 or k == d.size - 1:
        return {"peak_d": float(d[k]), "at_end": True, "best_index": k}
    a, b, _ = np.polyfit(d[k - 1:k + 2], m[k - 1:k + 2], 2)
    # the vertex, clamped to the fitted interval (twin_app.parabola_peak does the same): an unequal focus
    # spacing can put the raw vertex outside the sweep
    peak = float(-b / (2 * a)) if a < 0 else float(d[k])
    lo, hi = min(d[k - 1], d[k + 1]), max(d[k - 1], d[k + 1])
    return {"peak_d": min(max(peak, lo), hi), "at_end": False, "best_index": k}


def g_cam_1(tele: dict[str, Any]) -> dict[str, Any]:
    edges = tele.get("edges") or []
    r = [limiting_resolution(e.get("f10_cy_px"), tele.get("um_per_px")) for e in edges]
    sweep = tele.get("focus_sweep") or {}
    peak = sweep_peak(sweep.get("focus_d", []), sweep.get("measure", [])) if sweep else {"peak_d": None}
    have = {"um_per_px": tele.get("um_per_px") is not None, "focus_vs_measure": peak.get("peak_d") is not None,
            "in_focus_range": tele.get("in_focus_range") is not None, "edge_lp_mm": any(x is not None for x in r)}
    return {"camera": tele.get("camera"), "um_per_px": tele.get("um_per_px"), "scale_source": tele.get("scale_source"),
            "focus": peak, "focus_control": sweep.get("control"), "in_focus_range": tele.get("in_focus_range"),
            "R_lp_mm": r, "measured": have, "why": tele.get("why"), "pass": all(have.values())}


def g_cam_2(wide: dict[str, Any], tele: dict[str, Any], factor: float = OUT_RESOLVE) -> dict[str, Any]:
    def by_orientation(c: dict[str, Any]) -> dict[str, float]:
        out = {}
        for e in c.get("edges") or []:
            r = limiting_resolution(e.get("f10_cy_px"), c.get("um_per_px"))
            if r is not None:
                out[e["orientation"]] = r
        return out
    rw, rt = by_orientation(wide), by_orientation(tele)
    common = sorted(set(rw) & set(rt))
    if not common:
        return {"pass": False, "why": "no edge orientation measured on both cameras", "R_wide": rw, "R_tele": rt}
    ratios = {o: rt[o] / rw[o] for o in common}
    tele_wins = all(v >= factor for v in ratios.values())
    return {"R_wide_lp_mm": rw, "R_tele_lp_mm": rt, "ratio": ratios, "required": factor,
            "orientations": common, "orientations_missing": sorted((set(rw) | set(rt)) - set(common)),
            "winner": tele.get("camera") if tele_wins else wide.get("camera"), "tele_out_resolves": tele_wins,
            # G-CAM-2 is a measurement either way: it passes when both cameras were measured on a common edge
            "pass": True}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--wide", type=Path, required=True)
    ap.add_argument("--tele", type=Path, required=True)
    ap.add_argument("--out", type=Path)
    a = ap.parse_args(argv)
    wide = json.loads(a.wide.read_text(encoding="utf-8"))
    tele = json.loads(a.tele.read_text(encoding="utf-8"))
    res = {"G-CAM-1": g_cam_1(tele), "G-CAM-2": g_cam_2(wide, tele)}
    txt = json.dumps(res, indent=1, default=float)
    if a.out:
        a.out.write_text(txt + "\n", encoding="utf-8")
    print(txt)
    return 0 if all(v.get("pass") for v in res.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
