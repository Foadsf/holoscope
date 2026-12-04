"""G-LED-2 diagnostic (not a gate value): split the gate's residual into the LED's own light in the "unlit" region
and the subtraction error. (a) floor: mean LED-only image's mean in the unlit region over its mean in the LED-lit
region; the gate's per-image residual cannot fall below this while the LED itself reaches the region. (b) null:
the same subtraction applied to clean unlit frames (no LED in any of the three), measured in both regions, over
the LED-lit mean; this is the ambient-removal error itself.
usage: led2_diag.py DIR RUN [--out result.json]
"""
import argparse
import json
import sys
from pathlib import Path

import numpy as np

from holoscope import flash
from holoscope.capture import read_capture


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("dir")
    ap.add_argument("run")
    ap.add_argument("--out")
    a = ap.parse_args(argv)
    d = Path(a.dir)
    rep = json.loads((d / f"report_{a.run}.json").read_text(encoding="utf-8"))
    cap = read_capture(d / rep["files"]["capture"])
    imgs = flash.images(cap)
    req = flash.requested_mask(cap)
    pairs = flash.flash_pairs(req)
    ys, xs = flash.central_roi(imgs[0].shape, 0.8)
    fos = [flash.flash_only(cap, imgs, *p)[ys, xs] for p in pairs]
    mean_fo = np.mean(fos, axis=0)
    p99 = float(np.quantile(mean_fo, 0.99))
    lit = mean_fo >= np.quantile(mean_fo, 0.75)
    unlit = mean_fo < 0.02 * p99
    led_mean = float(mean_fo[lit].mean())
    clean = [k for k in range(1, len(req)) if not req[k] and not req[k - 1]]
    cs = set(clean)
    null_lit, null_unlit = [], []
    for k in clean:
        lo = next((j for j in range(k - 1, 0, -1) if j in cs), None)
        hi = next((j for j in range(k + 1, len(req)) if j in cs), None)
        if lo is None or hi is None or hi - lo > 2 * flash.MAX_PERIOD:
            continue
        f = flash.flash_only(cap, imgs, k, lo, hi)[ys, xs]
        null_lit.append(abs(float(f[lit].mean())) / led_mean)
        null_unlit.append(abs(float(f[unlit].mean())) / led_mean)
    out = {
        "run": a.run, "led_only_mean_lit_region_dn": led_mean, "led_only_p99_dn": p99,
        "unlit_region_fraction": float(unlit.mean()),
        "floor_led_light_in_unlit_region": float(mean_fo[unlit].mean()) / led_mean,
        "unlit_region_mean_dn_of_mean_led_only_image": float(mean_fo[unlit].mean()),
        "unlit_frames_mean_dn": float(np.mean([imgs[k].mean() for k in clean])),
        "null_frames": len(null_lit),
        "null_residual_lit_region_p90": float(np.quantile(null_lit, 0.9)) if null_lit else None,
        "null_residual_unlit_region_p90": float(np.quantile(null_unlit, 0.9)) if null_unlit else None,
    }
    js = json.dumps(out, indent=1)
    if a.out:
        Path(a.out).write_text(js + "\n", encoding="utf-8")
    print(js)
    return 0


if __name__ == "__main__":
    sys.exit(main())
