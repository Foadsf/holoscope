"""G-LIGHT-1 on a record taken while torch-sec1 and leds-sec1 were lit alternately (5 times each, torch first).

Lit frames are found by their mean level (two-level split); consecutive lit frames form a cluster; clusters alternate
torch, leds in the script's order. Each cluster's first and last lit frames (switching mid-readout) are dropped; its
difference image is the mean of the remaining lit frames minus the mean of the unlit frames just before and after.
usage: glight1_judge.py DIR RUN --out result.json
"""
import argparse
import json
import sys
from pathlib import Path

import numpy as np

from holoscope.capture import read_capture
from holoscope.gates import light as gl


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("dir")
    ap.add_argument("run")
    ap.add_argument("--out")
    a = ap.parse_args(argv)
    d = Path(a.dir)
    rep = json.loads((d / f"report_{a.run}.json").read_text())
    cap = read_capture(d / rep["files"]["capture"])
    imgs = np.stack([f.image().astype(np.float64) for f in cap.frames])
    m = imgs.mean(axis=(1, 2))
    lo, hi = np.percentile(m, 10), np.percentile(m, 99)
    lit = m > lo + 0.5 * (hi - lo)
    clusters, cur = [], []
    for i, v in enumerate(lit):
        if v:
            cur.append(i)
        elif cur:
            clusters.append(cur)
            cur = []
    if cur:
        clusters.append(cur)
    out = {"frames": len(m), "mean_level_unlit_p10": float(lo), "mean_level_lit_p99": float(hi),
           "clusters": [[c[0], c[-1]] for c in clusters]}
    if len(clusters) != 10:
        out["why"] = f"expected 10 lit clusters (5 per node), found {len(clusters)}"
    nodes = {"torch-sec1": [], "leds-sec1": []}
    pairs = {"torch-sec1": ([], [], []), "leds-sec1": ([], [], [])}
    for k, c in enumerate(clusters[:10]):
        node = "torch-sec1" if k % 2 == 0 else "leds-sec1"
        core = c[1:-1] if len(c) > 2 else c
        before = [i for i in range(max(0, c[0] - 6), c[0] - 1) if not lit[i]]
        after = [i for i in range(c[-1] + 2, min(len(m), c[-1] + 7)) if not lit[i]]
        if not core or not before or not after:
            continue
        ref = 0.5 * (imgs[before].mean(axis=0) + imgs[after].mean(axis=0))
        nodes[node].append(imgs[core].mean(axis=0) - ref)
        for i in core:
            pairs[node][0].append(imgs[i])
            pairs[node][1].append(imgs[before[-1]])
            pairs[node][2].append(imgs[after[0]])
    res = {}
    for node, diffs in nodes.items():
        pd = gl.pair_differences(*pairs[node])
        det = gl.detectability(pd)
        cents = [gl.highlight_centroid(df) for df in diffs]
        res[node] = {"lit_periods": len(diffs), "snr": det["snr"], "signal_dn": det["signal_dn"],
                     "centroids_xy": cents, "peak_dn": [float(df.max()) for df in diffs],
                     "mean_diff_level_dn": [float(df.mean()) for df in diffs]}
    a_, b_ = nodes["torch-sec1"], nodes["leds-sec1"]
    if a_ and b_:
        v = gl.emitter_verdict(res["torch-sec1"]["centroids_xy"], res["leds-sec1"]["centroids_xy"],
                               np.mean(a_, axis=0), np.mean(b_, axis=0), res["torch-sec1"]["snr"],
                               res["leds-sec1"]["snr"])
        out["G-LIGHT-1"] = v
    out["nodes"] = res
    js = json.dumps(out, indent=1, default=lambda o: np.asarray(o).tolist() if np.asarray(o).size <= 16 else str(np.shape(o)))
    if a.out:
        Path(a.out).write_text(js + "\n", encoding="utf-8")
    print(js)
    return 0


if __name__ == "__main__":
    sys.exit(main())
