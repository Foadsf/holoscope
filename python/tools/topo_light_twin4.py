"""Score rendered light-twin benches for G-TOPO-TWIN-4 and write one JSON per render and method (twin only).

Each render is a .npz written from light_synth.render (frames, unlit, z, label, ink, wall). Depth edges, signs and
shadow heights come from topo_light_eval.evaluate; the ratio part is scored here. Each argument is
split,seed,path[,depth,depth_seed]: no depth is method A (sign from the shadow's side), dff or mv is method B.

    python python/tools/topo_light_twin4.py OUT held-out,20,a.npz held-out,20,a.npz,mv,120 ...
    python python/tools/topo_light_twin4.py OUT --control control,30,c.npz[,mv,130]

--control: the render was made with control_rig() (sources on opposite sides of the lens) and the detector is told
each source at the other's position. --torch: the render was made with torch_rig() (the torch alone, the only usable
rear source on the test phone); with --control the detector is then told the torch mirrored through the lens.
"""
import json
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from holoscope.topo import light as L  # noqa: E402
from holoscope.topo import light_synth as S  # noqa: E402
from topo_light_eval import evaluate  # noqa: E402


def control_rig() -> S.Rig:
    """The swapped-source control's rig (docs/gates/TOPO.md, method B): two sources on opposite sides of the lens."""
    return S.Rig(sources={"flash": np.array([0.008, 0.0, 0.0]), "hr_red": np.array([-0.014, -0.003, 0.0])})


def torch_rig() -> S.Rig:
    """The torch-only rig (docs/gates/TOPO.md, torch-only addendum): the torch at the placeholder (8, 0, 0) mm."""
    return S.Rig(sources={"flash": np.array([0.008, 0.0, 0.0])}, powers={"flash": 1.0})


def ratio(d) -> float | None:
    """G-TOPO-RATIO-1's measure on a render: print contrast left in the flash/hr_red ratio (gate at most 0.1), over flat
    paper away from depth edges (ink fraction > 0.99 against < 0.01). None with one source: unmeasured."""
    if "hr_red" not in d:
        return None
    b = S.make_bench(np.random.default_rng(0), gap_mm=(0.0, 0.3))
    metal = [i for i, s in enumerate(b.slabs) if s.material == "metal"]
    lab, ink = d["label"], d["ink"]
    near_edge = L._box(S.edge_truth(None, d["z"], lab)["edge"].astype(float), 3) > 0
    flat = ~np.isin(lab, metal) & ~near_edge
    r = L.ratio_suppression(d["flash"], d["hr_red"], d["unlit"].astype(float), flat & (ink > 0.99), flat & (ink < 0.01))
    return r["suppression"]


def segments_pass(segs: dict) -> bool:
    """Part (3) per segment: every scored source passes, and at least one source was scored (a source with no start
    is left out by evaluate, so no source at all means nothing was measured, not a pass)."""
    return bool(segs) and all(v["pass"] for v in segs.values())


def score(split: str, seed: int, path: str, depth: str | None, depth_seed: int, control: bool,
          torch: bool = False) -> dict:
    d = np.load(path)
    if torch:
        rig = torch_rig()
        told = {k: -v for k, v in rig.sources.items()} if control else None  # mirrored through the lens
    else:
        rig = control_rig() if control else S.Rig()
        told = {"flash": rig.sources["hr_red"], "hr_red": rig.sources["flash"]} if control else None
    e = evaluate(d, rig=rig, det_sources=told, depth=depth, depth_seed=depth_seed)
    sup = ratio(d)
    edges = {k: e[k] for k in ("need_px", "detected_px", "recall", "precision", "sign", "sign_n", "sign_all",
                                "sign_per_source")}
    res = {
        "gate": "G-TOPO-TWIN-4", "source": "twin", "sim3d_twin": True, "split": split, "seed": seed,
        "method": f"B ({depth})" if depth else "A",
        "renderer": "light_synth.render(make_bench(rng, gap_mm=(0.0, 0.3)), rig, rng, ss=3), rng = default_rng(seed)",
        "sources_mm": {k: [float(x) * 1e3 for x in v] for k, v in rig.sources.items()},
        "ratio": ({"suppression": round(sup, 4), "gate_max": 0.1, "pass": sup <= 0.1} if sup is not None else
                  "UNMEASURED: one rear source"),
        "depth_edges": {**edges, "gate_min_recall": 0.9, "gate_min_precision": 0.9, "gate_min_sign": 0.95,
                        "pass": e["recall"] >= 0.9 and e["precision"] >= 0.9 and e["sign"] >= 0.95,
                        "sign_scope": "starts on edges whose predicted shadow from that source is at least 0.1 px "
                                      "(the gate's scope); sign_all: every matched start"},
        "shadow_height_per_start": e["shadow_height_per_start"],
        "shadow_height_per_segment": {**e["shadow_height_per_segment"],
                                      "pass": segments_pass(e["shadow_height_per_segment"])},
        "shadow_height_note": "part (3) is scored per segment (docs/gates/TOPO.md, per-segment addendum); the per-start "
                              "figures are kept beside it",
        "photometric_stereo": "UNMEASURED: one rear source" if torch else "not implemented",
        "highlight_sweep": "UNMEASURED: one rear source, static phone" if torch else "not implemented",
    }
    if depth:
        res["method_b"] = e["method_b"]
    if control:
        kind = "mirrored source" if torch else "swapped sources"
        expect = ("method A: sign flips on >= 90 % of starts in scope (sign <= 0.10)" if torch else
                  "method A: sign flips on >= 90 % of starts (sign <= 0.10); method B: (2) fails through recall or "
                  "precision below 0.9")
        res["control"] = {"kind": kind, "told_mm": {k: [float(x) * 1e3 for x in v] for k, v in told.items()},
                          "expect": expect}
    return res


def main() -> None:
    args = sys.argv[1:]
    out = args.pop(0)
    control = "--control" in args
    torch = "--torch" in args
    args = [a for a in args if a not in ("--control", "--torch")]
    os.makedirs(out, exist_ok=True)
    for arg in args:
        parts = arg.split(",")
        split, seed, path = parts[0], int(parts[1]), parts[2]
        depth = parts[3] if len(parts) > 3 else None
        depth_seed = int(parts[4]) if len(parts) > 4 else 0
        res = score(split, seed, path, depth, depth_seed, control, torch)
        tag = "A" if not depth else f"B-{depth}"
        with open(os.path.join(out, f"result_{split}_seed{seed}_{tag}.json"), "w", newline="\n") as f:
            json.dump(res, f, indent=1)
            f.write("\n")
        e = res["depth_edges"]
        print(f"{split} seed {seed} method {tag}: recall {e['recall']:.3f} precision {e['precision']:.3f} "
              f"sign {e['sign']:.3f} (n {e['sign_n']}) sign_all {e['sign_all']:.3f} "
              + (f"ratio {res['ratio']['suppression']:.4f} " if isinstance(res['ratio'], dict) else "ratio unmeasured ")
              + " ".join(f"{k} bias {v['bias_median_mm']:+.3f} mm (T_s {v['T_s_mm']:.3f})"
                         for k, v in res["shadow_height_per_start"].items())
              + " " + " ".join(f"{k} segments {v['n_pass']}/{v['n_segments']}"
                               for k, v in res["shadow_height_per_segment"].items() if k != "pass")
              + (f" decided {res['method_b']['decided']}/{res['method_b']['starts']}" if depth else ""))


if __name__ == "__main__":
    main()
