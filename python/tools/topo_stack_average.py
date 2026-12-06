"""Average N passes of the same focus stack into one stack (N frames per slice), after checking they are aligned.

Each pass is a topo_stack.py output over the same slice requests. Per slice, the passes' luma is averaged in float and
rounded to 8 bits. Before averaging, every pass is registered to pass 1 at the middle slice (ECC similarity, as
topo_dff_cause.ecc). If any pass is off by more than --max-shift px or its scale by more than --max-scale, nothing is
written and the exit code is 2.

    python python/tools/topo_stack_average.py PASS1 PASS2 PASS3 PASS4 --out DIR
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
from topo_dff_cause import ecc, small  # noqa: E402
from topo_phone import kept_slices, load_stack, luma  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("passes", nargs="+", type=Path)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--max-shift", type=float, default=0.3, help="px, at full resolution")
    ap.add_argument("--max-scale", type=float, default=2e-4, help="about 0.03 D of landing difference")
    a = ap.parse_args()
    stacks = [load_stack(p) for p in a.passes]
    n = len(stacks[0][0])
    for paths, fd, _ in stacks[1:]:
        if len(paths) != n or not np.allclose(fd, stacks[0][1]):
            raise SystemExit("the passes do not have the same slices")
    ref = n // 2
    red = max(1, cv2.imread(str(stacks[0][0][ref]), cv2.IMREAD_GRAYSCALE).shape[1] // 1000)
    a0 = small(stacks[0][0][ref], red)
    align = []
    for k, (paths, _, _) in enumerate(stacks[1:], start=2):
        r = ecc(a0, small(paths[ref], red), red)
        r["pass"] = k
        r["ok"] = bool(math.hypot(r["tx"], r["ty"]) <= a.max_shift and abs(r["scale"] - 1) <= a.max_scale)
        align.append(r)
        print(f"pass {k} vs 1 at slice {ref}: shift ({r['tx']:+.3f}, {r['ty']:+.3f}) px scale {r['scale']:.6f} "
              f"cc {r['cc']:.4f} {'ok' if r['ok'] else 'MISALIGNED'}", flush=True)
    a.out.mkdir(parents=True, exist_ok=True)
    meta = json.loads((a.passes[0] / "stack.json").read_text())
    if not all(r["ok"] for r in align):
        (a.out / "average.json").write_text(json.dumps({"aligned": False, "alignment": align}, indent=1) + "\n")
        print("not averaged: a pass is misaligned")
        return 2
    kept = [kept_slices(s[0], s[2]) for s in stacks]  # load_stack drops slices: index the ones it kept (#102)
    prefix = meta["prefix"] + f"avg{len(stacks)}"
    slices, noise = [], []
    for i in range(n):
        frames = np.stack([luma(s[0][i]).astype(np.float64) for s in stacks])
        if i == ref:  # temporal noise per pixel over the passes, a robust spread over the image
            sd = frames.std(0, ddof=1)
            noise = {"temporal_sd_dn_median": float(np.median(sd)), "temporal_sd_dn_p90": float(np.percentile(sd, 90))}
        avg = np.clip(np.rint(frames.mean(0)), 0, 255).astype(np.uint8)
        run = f"{prefix}-{i:02d}"
        cv2.imwrite(str(a.out / f"photo_{run}.png"), avg)
        e = dict(kept[0][i])
        e.update({"run_id": run, "averaged_from": [k[i]["run_id"] for k in kept]})
        slices.append(e)
    out = {k: v for k, v in meta.items() if k not in ("slices", "dropped")}
    out.update({"prefix": prefix, "passes": [str(p.name) for p in a.passes], "frames_per_slice": len(stacks),
                "alignment": align, "noise_at_ref_slice": noise, "slices": slices})
    (a.out / "stack.json").write_text(json.dumps(out, indent=1) + "\n")
    (a.out / "average.json").write_text(json.dumps({"aligned": True, "alignment": align,
                                                    "noise_at_ref_slice": noise}, indent=1) + "\n")
    print(f"{n} slices averaged over {len(stacks)} passes -> {a.out}; noise {noise}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
