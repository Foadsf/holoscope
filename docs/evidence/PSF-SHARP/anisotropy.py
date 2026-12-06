"""sigma_x (right edge, near-vertical) and sigma_y (bottom edge, near-horizontal) of the card's dark square, with the
committed slanted-edge fit, on every capture given. Offline; no phone.
Usage: python anisotropy.py FILE...   (with python/ on PYTHONPATH); prints one JSON line per file."""
import json
import sys
from pathlib import Path

from holoscope import sharpen as S

rows = []
for a in sys.argv[1:]:
    p = Path(a)
    try:
        y, _ = S.load_luma(p)
        sq = S.find_dark_square(y)
    except Exception as e:  # noqa: BLE001 - report and go on
        rows.append({"file": str(p.parent.name + "/" + p.name), "error": repr(e)[:120]})
        continue
    r = {"file": p.parent.name + "/" + p.name, "box": sq["box"]}
    for e, k in (("right", "x"), ("bottom", "y")):
        roi, _ = S.edge_roi(y, sq["box"], e)
        m = S.slanted_edge(roi)
        r[f"sigma_{k}"] = round(m["sigma_px"], 3)
        r[f"mtf50_{k}"] = round(m["mtf50_cy_px"], 4)
        r[f"valid_{k}"] = bool(m["valid"])
        r[f"rms_{k}"] = round(m["erf_fit_rms"], 4)
    rows.append(r)
    print(json.dumps(r), flush=True)
