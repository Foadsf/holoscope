"""NCC of the first Super-res DNG frame at zoom 1 vs zoom 2 (8 x 8 block means of the CFA). argv: dir, out json."""
import json
import sys
from pathlib import Path

import numpy as np

from holoscope import dng

d = Path(sys.argv[1])


def load(name):
    tags, px = dng.read(d / name)
    return px.astype(np.float64)


def down(a, k):
    h, w = (a.shape[0] // k) * k, (a.shape[1] // k) * k
    return a[:h, :w].reshape(h // k, k, w // k, k).mean(axis=(1, 3))


def ncc(a, b):
    a, b = a - a.mean(), b - b.mean()
    return float((a * b).sum() / np.sqrt((a * a).sum() * (b * b).sum()))


z1, z2 = load("raw_hso_sr_z1_00.dng"), load("raw_hso_sr_z2_00.dng")
d1, d2 = down(z1, 8), down(z2, 8)
h, w = z1.shape
c = z1[h // 4: h // 4 + h // 2, w // 4: w // 4 + w // 2]
up = np.kron(down(c, 4), np.ones((1, 1)))
res = {"shape_z1": list(z1.shape), "shape_z2": list(z2.shape), "std_z1_down8": float(d1.std()),
       "ncc_z1_z2": ncc(d1, d2), "control_ncc_z2_vs_centre_half_of_z1": ncc(d2[:up.shape[0], :up.shape[1]], up)}
print(json.dumps(res, indent=1))
Path(sys.argv[2]).write_text(json.dumps(res, indent=1) + "\n")
