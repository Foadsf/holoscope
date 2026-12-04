"""Score rendered light-twin benches for G-TOPO-TWIN-4 and write one JSON per render (twin only).

Each render is a .npz written from light_synth.render (frames, unlit, z, label, ink, wall). Depth edges and shadow heights
come from the frozen evaluator topo_light_eval.py (run as is, its printed numbers parsed); the ratio part is scored here.

    python python/tools/topo_light_twin4.py OUT tuning,0,a.npz held-out,10,b.npz ...
"""
import json
import os
import re
import subprocess
import sys

import numpy as np

from holoscope.topo import light as L
from holoscope.topo import light_synth as S

EVAL = os.path.join(os.path.dirname(os.path.abspath(__file__)), "topo_light_eval.py")
NUM = r"([-+]?\d+\.\d+)"


def ratio(path: str) -> float:
    """G-TOPO-RATIO-1's measure on a render: print contrast left in the flash/hr_red ratio (gate at most 0.1), over flat
    paper away from depth edges (ink fraction > 0.99 against < 0.01)."""
    d = np.load(path)
    b = S.make_bench(np.random.default_rng(0), gap_mm=(0.0, 0.3))
    metal = [i for i, s in enumerate(b.slabs) if s.material == "metal"]
    lab, ink = d["label"], d["ink"]
    near_edge = L._box(S.edge_truth(None, d["z"], lab)["edge"].astype(float), 3) > 0
    flat = ~np.isin(lab, metal) & ~near_edge
    r = L.ratio_suppression(d["flash"], d["hr_red"], d["unlit"].astype(float), flat & (ink > 0.99), flat & (ink < 0.01))
    return r["suppression"]


def score(split: str, seed: int, path: str) -> dict:
    ev = subprocess.run([sys.executable, EVAL, path], capture_output=True, text=True, check=True).stdout
    m = re.search(r"need (\d+) det (\d+) recall " + NUM + " precision " + NUM + " sign " + NUM, ev)
    edges = {"need_px": int(m[1]), "detected_px": int(m[2]), "recall": float(m[3]), "precision": float(m[4]),
             "sign": float(m[5])}
    heights = {}
    for k, n, med, sd, tru, ts, w in re.findall(
            r"(\w+) n (\d+) step est-truth median " + NUM + r" mm, robust sd " + NUM + r" mm, truth median " + NUM +
            r" mm, T_s " + NUM + r" mm, within T_s " + NUM, ev):
        heights[k] = {"starts": int(n), "bias_median_mm": float(med), "robust_sd_mm": float(sd),
                      "truth_median_mm": float(tru), "T_s_mm": float(ts), "within_T_s_fraction": float(w)}
    sup = ratio(path)
    return {
        "gate": "G-TOPO-TWIN-4", "source": "twin", "sim3d_twin": True, "split": split, "seed": seed,
        "renderer": "light_synth.render(make_bench(rng, gap_mm=(0.0, 0.3)), Rig(), rng, ss=3), rng = default_rng(seed)",
        "sources_mm": {k: [float(x) * 1e3 for x in v] for k, v in S.Rig().sources.items()},
        "ratio": {"suppression": round(sup, 4), "gate_max": 0.1, "pass": sup <= 0.1},
        "depth_edges": {**edges, "gate_min_recall": 0.9, "gate_min_precision": 0.9, "gate_min_sign": 0.95,
                        "pass": edges["recall"] >= 0.9 and edges["precision"] >= 0.9 and edges["sign"] >= 0.95},
        "shadow_height_per_start": heights,
        "shadow_height_note": "scored per start, not per segment as the gate is written; a median bias above T_s fails "
                              "the per-segment test whatever the segmentation",
        "photometric_stereo": "not implemented", "highlight_sweep": "not implemented",
    }


def main() -> None:
    out = sys.argv[1]
    os.makedirs(out, exist_ok=True)
    for arg in sys.argv[2:]:
        split, seed, path = arg.split(",", 2)
        res = score(split, int(seed), path)
        with open(os.path.join(out, f"result_{split}_seed{seed}.json"), "w", newline="\n") as f:
            json.dump(res, f, indent=1)
            f.write("\n")
        e = res["depth_edges"]
        print(f"{split} seed {seed}: recall {e['recall']:.3f} precision {e['precision']:.3f} sign {e['sign']:.3f} "
              f"ratio {res['ratio']['suppression']:.4f} "
              + " ".join(f"{k} bias {v['bias_median_mm']:+.3f} mm (T_s {v['T_s_mm']:.3f})"
                         for k, v in res["shadow_height_per_start"].items()))


if __name__ == "__main__":
    main()
