"""Landing differences from magnification (docs/evidence/FOCUS-SEARCH/2026-12-06-prewind/README.md).
dD = ln(s) / 0.00636 with s the ECC affine scale of a photo against R, lumas reduced 4x. argv: dir, out json."""
import json
import math
import sys
from pathlib import Path

import cv2
import numpy as np

SLOPE = 0.00636  # scale per diopter, G-TOPO-DFF-1 cause study
RED = 4
CRIT = (cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 300, 1e-8)
d = Path(sys.argv[1])


def small(run):
    img = cv2.imread(str(d / f"photo_{run}.png"), cv2.IMREAD_GRAYSCALE)
    return cv2.resize(img, None, fx=1 / RED, fy=1 / RED, interpolation=cv2.INTER_AREA).astype(np.float32)


def scale(a, b):
    w = np.eye(2, 3, dtype=np.float32)
    cc, w = cv2.findTransformECC(a, b, w, cv2.MOTION_AFFINE, CRIT, None, 5)
    return math.sqrt(abs(np.linalg.det(w[:, :2].astype(np.float64)))), float(cc)


res = {"slope_per_d": SLOPE, "reduce": RED}
for b in ("A", "B"):
    r = small(f"hsp_{b}_R")
    res[b] = {"std_R": float(r.std())}
    for k in ("R2", "U", "H"):
        s, cc = scale(r, small(f"hsp_{b}_{k}"))
        res[b][k] = {"scale_vs_R": s, "dD": math.log(s) / SLOPE, "ecc_cc": cc}
print(json.dumps(res, indent=1))
Path(sys.argv[2]).write_text(json.dumps(res, indent=1) + "\n")
