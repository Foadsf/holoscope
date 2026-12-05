"""End-to-end bit check of a phone merge: re-merge the run's frame DNGs with the core's CPU merge (C ABI) and compare
every sample of the phone's merged DNG with floor(v * scale + offset + 0.5), as hsp_burst_merged_dng writes it.
Usage: python check_merge_bits.py DIR RUN_ID [--negative]  (HOLOSCOPE_LIB = the core's shared library); --negative
changes one input sample of the last frame by 1 DN before merging, so the check must report mismatches."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np

from holoscope import dng, rawnative
from holoscope.rawmerge import NoiseModel


def main() -> int:
    d, run = Path(sys.argv[1]), sys.argv[2]
    rep = json.loads((d / f"report_{run}.json").read_text(encoding="utf-8"))
    raw = rep["raw"]
    frames = raw["frames"]
    w, h = raw["size"]
    nmj = rep.get("noise_model")
    nm = NoiseModel.from_json(nmj.get("model", nmj)) if nmj else NoiseModel()  # the app reports {"model": {...}}
    align = bool(rep.get("params", {}).get("align", True))
    out = {"run": run, "merges": []}
    with rawnative.Burst(w, h, int(raw["white_level"])) as b:
        pos = {}
        for f in frames:
            _, img = dng.read(d / f["dng"])
            if "--negative" in sys.argv and f is frames[-1]:
                img = img.copy()
                img[h // 2, w // 2] += 1
            pos[f["index"]] = b.add(img, f["black"], f["exposure_ns"] / 1e9, f["iso"])
        for g, m in enumerate(rep.get("merge") or []):
            idx = [pos[k] for k in m["frames"]]
            core, st = b.merge(idx, m["frames"].index(m["ref"]), nm, align, slot=g)
            want = np.clip(np.floor(core.astype(np.float64) * m["scale"] + m["offset"] + 0.5), 0, 65535)
            _, got = dng.read(d / m["dng"])
            mism = int((got.astype(np.float64) != want).sum())
            out["merges"].append({"group": g, "backend_phone": m.get("backend"), "samples": int(want.size),
                                  "mismatching_samples": mism, "scale": m["scale"], "offset": m["offset"],
                                  "offsets_phone": m["offsets_raw"], "offsets_laptop_cpu": st["offsets_raw"],
                                  "rejected_phone": m["rejected_fraction"], "rejected_laptop_cpu": st["rejected_fraction"],
                                  "mean_weight_phone": m["mean_weight"], "mean_weight_laptop_cpu": st["mean_weight"]})
    print(json.dumps(out, indent=1))
    return 0 if out["merges"] and all(x["mismatching_samples"] == 0 for x in out["merges"]) else 1


if __name__ == "__main__":
    sys.exit(main())
