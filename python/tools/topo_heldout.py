"""Held-out bench procedures (docs/evidence/G-TOPO-DFF-1/2026-12-05-heldout/PLAN.md), fixed before any reading.

    python python/tools/topo_heldout.py range DISCOVERY_STACK --out DIR
    python python/tools/topo_heldout.py settle PROBE_STACK... --out DIR

`range` finds the focus range and the probe focus from a coarse discovery sweep. `settle` decides from single-photo
probe stacks, in capture order, whether the bench is stable. Nothing here is fitted to an earlier bench.
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

import numpy as np

STEP_D = 0.06  # slice step of the DFF stacks, diopters
MARGIN_D = 0.5  # beyond the 2nd and 98th percentile of the valid cells' depth
MAX_WIDTH_D = 3.0  # at most 51 slices at 0.06 D
MIN_CELLS = 1000  # fewer valid cells: no scene in range, the set is not taken
SETTLE_SPAN_S = 1680.0  # 28 min from the first probe to the last
SETTLE_SHIFT_PX = 0.3  # every probe within this of the first (pair A's averaging check)
SETTLE_GRAV_DEG = 0.1  # every probe's gravity within this of the first's


def focus_range(depth_d: np.ndarray, step: float = STEP_D, margin: float = MARGIN_D, max_width: float = MAX_WIDTH_D,
                min_cells: int = MIN_CELLS) -> dict:
    """PLAN.md step 2: the stack range from the valid cells' depth (diopters) of the discovery sweep."""
    d = np.asarray(depth_d, float)
    d = d[np.isfinite(d)]
    out = {"cells": int(d.size)}
    if d.size < min_cells:
        out["ok"] = False
        return out
    p2, p50, p98 = (float(v) for v in np.percentile(d, [2, 50, 98]))
    lo, hi = p2 - margin, p98 + margin
    centred = hi - lo > max_width
    if centred:
        lo = p50 - max_width / 2
    lo = round(math.floor(lo / step + 1e-9) * step, 4)
    n_max = round(max_width / step) + 1
    n = n_max if centred else min(n_max, math.ceil((hi - lo) / step - 1e-9) + 1)
    out.update({"ok": True, "p2_d": p2, "p50_d": p50, "p98_d": p98, "centred": centred, "lo": lo,
                "hi": round(lo + (n - 1) * step, 4), "slices": n, "probe_d": round(round(p50 / step) * step, 4),
                "z_median_mm": 1000.0 / p50})
    return out


def settle_verdict(t_s, shift_px, grav_deg, span_s: float = SETTLE_SPAN_S, max_shift: float = SETTLE_SHIFT_PX,
                   max_grav: float = SETTLE_GRAV_DEG) -> dict:
    """PLAN.md step 1: stable if the probes span at least span_s and every probe stays within max_shift px and
    max_grav degrees of the first."""
    t, s, g = (np.asarray(v, float) for v in (t_s, shift_px, grav_deg))
    span = float(t[-1] - t[0])
    out = {"probes": int(t.size), "span_s": span, "max_shift_px": float(s.max()), "max_gravity_deg": float(g.max()),
           "criterion": {"span_s": span_s, "max_shift_px": max_shift, "max_gravity_deg": max_grav}}
    out["settled"] = bool(span >= span_s and out["max_shift_px"] <= max_shift and out["max_gravity_deg"] <= max_grav)
    return out


def _probe(d: Path) -> tuple[Path, float, np.ndarray]:
    meta = json.loads((d / "stack.json").read_text())
    e = meta["slices"][0]
    rep = json.loads((d / f"report_{e['run_id']}.json").read_text())
    return d / f"photo_{e['run_id']}.png", float(e["t_sensor_ns"]) * 1e-9, np.asarray(
        rep["image"]["gravity"]["accel_device"], float)


def settle(probes: list[Path]) -> dict:
    import cv2

    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from topo_dff_cause import ecc, small

    rows = [_probe(p) for p in probes]
    red = max(1, cv2.imread(str(rows[0][0]), cv2.IMREAD_GRAYSCALE).shape[1] // 1000)
    a0, g0 = small(rows[0][0], red), rows[0][2]
    t, sh, gr, regs = [], [], [], []
    for (path, ts, g), p in zip(rows, probes):
        r = ecc(a0, small(path, red), red)
        r["probe"] = p.name
        regs.append(r)
        t.append(ts)
        sh.append(math.hypot(r["tx"], r["ty"]))
        gr.append(math.degrees(math.acos(float(np.clip(g0 @ g / np.linalg.norm(g0) / np.linalg.norm(g), -1, 1)))))
    out = settle_verdict(np.array(t) - t[0], sh, gr)
    out.update({"registration": regs, "gravity_deg": gr, "t_s": (np.array(t) - t[0]).tolist(),
                "scale_range": [min(r["scale"] for r in regs), max(r["scale"] for r in regs)]})
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("range", help="focus range from a discovery sweep")
    r.add_argument("stack", type=Path)
    r.add_argument("--out", type=Path, required=True)
    s = sub.add_parser("settle", help="settling verdict over probe stacks in capture order")
    s.add_argument("probes", nargs="+", type=Path)
    s.add_argument("--out", type=Path, required=True)
    a = ap.parse_args()
    a.out.mkdir(parents=True, exist_ok=True)
    if a.cmd == "range":
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from topo_phone import analyse

        res = analyse(a.stack, a.out, "disc")
        out = focus_range(res["_res"].depth_d[res["_res"].valid])
        out.update({"stack": a.stack.name, "slices_used": res["slices_used"],
                    "focus_d_used": [res["focus_d"][0], res["focus_d"][-1]]})
        (a.out / "range.json").write_text(json.dumps(out, indent=1) + "\n")
    else:
        out = settle(a.probes)
        (a.out / "settle.json").write_text(json.dumps(out, indent=1) + "\n")
        out = {k: v for k, v in out.items() if k not in ("registration", "gravity_deg", "t_s")}
    print(json.dumps(out, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
