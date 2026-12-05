"""G-LIGHT-2 (SNR per source) and G-LIGHT-4 (tags vs measured class) on light_interleave runs.

usage: light_judge.py DIR run [run ...] --out result.json
"""
import argparse
import json
import sys
from pathlib import Path

import numpy as np

from holoscope.capture import FLAG_LIT_REQUESTED, read_capture
from holoscope.gates import light as gl
from holoscope.light_tags import LIT, UNLIT, read_switches, tags


def frame_rows(cap):
    out = []
    for f in cap.frames:
        h = f.header
        out.append((int(h.t_sensor_ns), int(h.exposure_ns), int(h.rolling_shutter_skew_ns)))
    return out


def judge(d: Path, run: str) -> dict:
    rep = json.loads((d / f"report_{run}.json").read_text())
    res = {"run": run, "status": rep.get("status"), "source": rep.get("params", {}).get("source"),
           "warnings": rep.get("warnings")}
    files = rep.get("files") or {}
    if "capture" not in files:
        return res
    cap = read_capture(d / files["capture"])
    imgs = [f.image().astype(np.float64) for f in cap.frames]
    rows = frame_rows(cap)
    if "light" in files:
        sw = read_switches(d / files["light"])
        tg = tags(rows, sw)
        res["light"] = rep.get("light")
        on = [t for t, k in sw if k == 1]
        first = [t for t, k in sw if k == 2]
        lat = [min((f - o for f in first if f >= o), default=None) for o in on]
        res["on_to_first_event_ms"] = [None if x is None else x / 1e6 for x in lat]
    else:  # torch interleave: the request flag of each frame (FrameHeader)
        tg = [LIT if (f.header.flags & FLAG_LIT_REQUESTED) else UNLIT for f in cap.frames]
    res["tags"] = {"lit": tg.count(LIT), "unlit": tg.count(UNLIT), "transition": tg.count(-1)}
    lit_i = [i for i, t in enumerate(tg) if t == LIT]
    unl_i = [i for i, t in enumerate(tg) if t == UNLIT]
    if not lit_i or not unl_i:
        res["why"] = "no lit or no unlit frames"
        return res
    # each lit frame against the nearest unlit frame before and after it
    lit, before, after = [], [], []
    for i in lit_i:
        b = [j for j in unl_i if j < i]
        a = [j for j in unl_i if j > i]
        if b and a:
            lit.append(imgs[i])
            before.append(imgs[b[-1]])
            after.append(imgs[a[0]])
    if len(lit) < 4:
        res["why"] = f"only {len(lit)} lit frames with unlit neighbours"
        return res
    diffs = gl.pair_differences(lit, before, after)
    det = gl.detectability(diffs)
    res["G-LIGHT-2"] = det
    # measured class per frame: mean over the source's region (top 1 % of the mean difference) split in two levels
    if not det.get("usable"):
        res["G-LIGHT-4"] = {"pass": None, "why": "not a usable source (G-LIGHT-2 SNR below 5): tagging is not judged"}
        return res
    region = np.asarray(det["region"], bool)  # chosen on the first half of the pairs (detectability)
    sig = np.array([im[region].mean() for im in imgs])
    lo, hi = np.median(sig[unl_i]), np.median(sig[lit_i])
    measured = [bool(s > 0.5 * (lo + hi)) for s in sig]
    keep = [i for i, t in enumerate(tg) if t != -1]
    res["G-LIGHT-4"] = gl.tagging_agreement([tg[i] == LIT for i in keep], [measured[i] for i in keep])
    res["region_signal_dn"] = {"unlit_median": float(lo), "lit_median": float(hi)}
    return res


def _plain(o):
    a = np.asarray(o)
    if a.ndim == 0:
        return a.item()
    return a.tolist() if a.size <= 16 else f"array {a.shape} {a.dtype}"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("dir")
    ap.add_argument("runs", nargs="+")
    ap.add_argument("--out")
    a = ap.parse_args(argv)
    out = [judge(Path(a.dir), r) for r in a.runs]
    js = json.dumps(out, indent=1, default=_plain)
    if a.out:
        Path(a.out).write_text(js + "\n", encoding="utf-8")
    print(js)
    return 0


if __name__ == "__main__":
    sys.exit(main())
