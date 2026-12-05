"""G-SHAKE-1 diagnostic (not a gate value): the correlation-versus-offset curve of each burst, to see how sharply
the peak is defined. Reports the peak, the offsets whose r is within 0.01 and 0.02 of it, and the curve itself.
usage: shake1_diag.py DIR RUN [RUN...] --out diag.json
"""
import argparse
import json
import sys
from pathlib import Path

import numpy as np

from holoscope import shake
from holoscope.gates.shake import load_burst


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("dir")
    ap.add_argument("runs", nargs="+")
    ap.add_argument("--out")
    a = ap.parse_args(argv)
    out = {}
    for run in a.runs:
        bu = load_burst(Path(a.dir), run)
        r = shake.estimate_offset(bu.images, bu.timing, bu.gyro, bu.f_px, bu.orientation, 8)
        off = np.asarray(r["offsets_ms"], float)
        cur = np.asarray(r["r_curve"], float)
        k = int(np.nanargmax(cur))
        within = {f"within_{d}": [float(off[cur >= cur[k] - d].min()), float(off[cur >= cur[k] - d].max())]
                  for d in (0.01, 0.02)}
        out[run] = {"peak_ms": float(off[k]), "peak_r": float(cur[k]), **within,
                    "curve_ms_r": [[float(o), round(float(c), 4)] for o, c in zip(off[::4], cur[::4])]}
        print(run, out[run]["peak_ms"], round(out[run]["peak_r"], 3), within)
    if a.out:
        Path(a.out).write_text(json.dumps(out, indent=1) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
