"""NCC of the zoom A/B photos (predictions in docs/evidence/ZOOM/2026-12-06-zoom-ratio/README.md). argv: dir, out_dir."""
import json
import sys
from pathlib import Path

import numpy as np

from PIL import Image
from holoscope.pngio import read_png

d, out = Path(sys.argv[1]), Path(sys.argv[2])


def luma(name):
    a = read_png(d / name)[0].astype(np.float64)
    return a.mean(axis=2) if a.ndim == 3 else a


def down(a, k):
    h, w = (a.shape[0] // k) * k, (a.shape[1] // k) * k
    return a[:h, :w].reshape(h // k, k, w // k, k).mean(axis=(1, 3))


def ncc(a, b):
    h, w = min(a.shape[0], b.shape[0]), min(a.shape[1], b.shape[1])
    a, b = a[:h, :w] - a[:h, :w].mean(), b[:h, :w] - b[:h, :w].mean()
    return float((a * b).sum() / np.sqrt((a * a).sum() * (b * b).sum()))


a2, b2, b1 = luma("photo_hsz_A_z2.png"), luma("photo_hsz_B_z2.png"), luma("photo_hsz_B_z1.png")
h, w = b1.shape
centre = b1[h // 4: h // 4 + h // 2, w // 4: w // 4 + w // 2]
da2, db2, dc = down(a2, 8), down(b2, 8), down(centre, 4)
res = {"shape": list(a2.shape), "std_a2_down8": float(da2.std()), "mean_a2": float(a2.mean()),
       "ncc_a2_b2": ncc(da2, db2), "ncc_b2_b1centre": ncc(db2, dc), "ncc_b2_b1whole_control": ncc(db2, down(b1, 8))}
print(json.dumps(res, indent=1))
(out / "ncc.json").write_text(json.dumps(res, indent=1) + "\n")
for n, a in (("A_z2_down8", da2), ("B_z2_down8", db2), ("B_z1_centre_down4", dc)):
    Image.fromarray(np.clip(a, 0, 255).astype(np.uint8)).save(out / f"{n}.png")
