"""PSF-SHARP phone run: judge the sharpened photo against the plain merge on the held-out edge.

Usage: python -I evaluate.py RUN_DIR   (with python/ on PYTHONPATH)
RUN_DIR holds the run's reports (report_*.json), their photo_<run>.png files and merged_<run>_g0.dng files.
Writes RUN_DIR/result.json and RUN_DIR/crop_1to1.png (the card text above the square, plain | sharpened, 1:1).
"""
import json
import sys
from pathlib import Path

import numpy as np
from PIL import Image

from holoscope import sharpen as S

run = Path(sys.argv[1])
reps = []
for p in sorted(run.glob("report_*.json")):
    j = json.loads(p.read_text(encoding="utf-8"))
    if j.get("action") == "raw_burst":
        reps.append(j)
sharp = [j for j in reps if (j["merge"][0].get("preview") or {}).get("sharpen", {}).get("applied")]
plain = [j for j in reps if (j["merge"][0].get("preview") or {}).get("sharpen", {}).get("applied") is False]
if len(sharp) != 1 or len(plain) != 1:
    sys.exit(f"want one sharpened and one plain shot, have {len(sharp)} and {len(plain)}")
sharp, plain = sharp[0], plain[0]


def png_of(j):
    return run / j["merge"][0]["preview"]["png"]


def dng_of(j):
    return run / j["merge"][0]["dng"]


out = {"sharp_run": sharp["run_id"], "plain_run": plain["run_id"],
       "focus_d": {"sharp": sharp["params"]["focus_d"], "plain": plain["params"]["focus_d"]},
       "sharpen": sharp["merge"][0]["preview"]["sharpen"],
       "timings_ms": {"sharp": sharp["timings_ms"], "plain": plain["timings_ms"]}}
images = {"sharp_png": png_of(sharp), "plain_png": png_of(plain), "sharp_dng": dng_of(sharp),
          "plain_dng": dng_of(plain)}
lumas = {}
for k, p in images.items():
    y, _ = S.load_luma(p)
    lumas[k] = y
    sq = S.find_dark_square(y)
    roi, _ = S.edge_roi(y, sq["box"], S.HELD_OUT_EDGE)
    r = S.slanted_edge(roi)
    out[k] = {"file": p.name, "square": sq["box"], **{x: r[x] for x in ("valid", "phase_coverage_px", "mtf50_cy_px",
                                                                         "overshoot", "undershoot", "sigma_px",
                                                                         "edge_angle_deg")}}
s, pl = out["sharp_png"], out["plain_png"]
gain = s["mtf50_cy_px"] / pl["mtf50_cy_px"]
dng_ratio = out["sharp_dng"]["mtf50_cy_px"] / out["plain_dng"]["mtf50_cy_px"]
added = sharp["timings_ms"].get("photo_render_ms", float("nan")) - plain["timings_ms"].get("photo_render_ms",
                                                                                            float("nan"))
out["verdicts"] = {
    "P1-default": "see run_log (format row and Sharpen chip before any tap)",
    "P2-sharpened": "PASS" if sharp["status"] == "ok" and out["sharpen"].get("applied")
    and abs(out["sharpen"].get("psf_focus_d", 99) - sharp["params"]["focus_d"]) <= 0.5 else "FAIL",
    "P3-mtf50": ("PASS" if gain >= 1.3 else "FAIL") if s["valid"] and pl["valid"] else "NOT MEASURED",
    "P4-ringing": ("PASS" if s["overshoot"] <= 0.10 and s["undershoot"] <= 0.10 else "FAIL") if s["valid"]
    else "NOT MEASURED",
    "P5-time": "PASS" if out["sharpen"].get("sharpen_ms", 1e9) <= 3000 and added <= 3000 else "FAIL",
    "P6-dng-untouched": ("PASS" if abs(dng_ratio - 1) <= 0.15 else "FAIL")
    if out["sharp_dng"]["valid"] and out["plain_dng"]["valid"] else "NOT MEASURED",
}
out["mtf50_gain"] = gain
out["dng_mtf50_ratio"] = dng_ratio
out["added_ms"] = added
# 1:1 crop: the card text above the square (from the sharpened photo's own square), plain | sharpened
t, l, b, r = out["sharp_png"]["square"]
y0, y1, x0, x1 = max(t - 330, 0), max(t - 30, 0), l, min(r, l + 700)
crops = []
for k in ("plain_png", "sharp_png"):
    a = np.asarray(Image.open(images[k]).convert("RGB"))[y0:y1, x0:x1]
    crops.append(a)
gap = np.full((crops[0].shape[0], 8, 3), 255, np.uint8)
Image.fromarray(np.hstack([crops[0], gap, crops[1]])).save(run / "crop_1to1.png")
out["crop"] = {"rows": [y0, y1], "cols": [x0, x1], "left": "plain", "right": "sharpened"}
(run / "result.json").write_text(json.dumps(out, indent=1, default=float) + "\n", encoding="utf-8")
print(json.dumps({"verdicts": out["verdicts"], "mtf50_gain": gain, "sharp": s, "plain": pl,
                  "dng_ratio": dng_ratio, "added_ms": added}, indent=1, default=float))
