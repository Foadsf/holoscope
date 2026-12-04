import sys

import numpy as np

from holoscope.topo import light as L
from holoscope.topo import light_synth as S

d = np.load(sys.argv[1])
rig = S.Rig()
U = d["unlit"].astype(float)
z, lab = d["z"], d["label"]
t = S.edge_truth(None, z, lab)
edge, higher = t["edge"], t["higher"]
low = edge & ~higher
H, W = z.shape
# predicted shadow per low-side truth pixel, per source
pred = np.zeros(z.shape)
for dy, dx in ((0, 1), (0, -1), (1, 0), (-1, 0)):
    nb = np.roll(np.roll(z, -dy, 0), -dx, 1)  # neighbour at (y+dy, x+dx)
    nbh = np.roll(np.roll(higher, -dy, 0), -dx, 1)
    dz = nb - z
    for k, b in rig.sources.items():
        toward = b[0] * dx + b[1] * dy  # the higher neighbour lies toward the source
        w = rig.f_px * max(toward, 0) * dz / rig.z0 ** 2
        pred = np.where(low & nbh & (dz > 0), np.maximum(pred, w), pred)
need = low & (pred >= 0.1)
sh = {k: L.shadows(L.q_map(d[k], U), rig.sources[k]) for k in rig.sources}
det = L.depth_edges(sh)["edge"]


def dil(m, r=2):
    return L._box(m.astype(float), r) > 0


rec = (need & dil(det)).sum() / max(need.sum(), 1)
prec = (det & dil(edge)).sum() / max(det.sum(), 1)
# sign: one step toward the source must be the higher side
ok_sign, n_sign = 0, 0
for k, s in sh.items():
    ys, xs = np.nonzero(s.start & np.nan_to_num(s.area_px > 0.08, nan=False) & dil(edge))
    for y, x in zip(ys, xs):
        hy = [int(round(y - j * s.direction[1])) for j in (1, 2)]
        hx = [int(round(x - j * s.direction[0])) for j in (1, 2)]
        n_sign += 1
        ok_sign += any(0 <= a < H and 0 <= b < W and higher[a, b] for a, b in zip(hy, hx))
print(f"need {need.sum()} det {det.sum()} recall {rec:.3f} precision {prec:.3f} sign {ok_sign / max(n_sign, 1):.3f}")
# shadow heights along the blade's left edge, per source, against the truth step there
for k, s in sh.items():
    m = s.start & np.isfinite(s.area_px) & dil(need)
    ys, xs = np.nonzero(m)
    if not len(ys):
        continue
    b = np.linalg.norm(rig.sources[k][:2])
    dzs = L.step_from_shadow(s.area_px[ys, xs], b, rig.z0, rig.f_px)
    print(k, "n", len(ys), "dz est p25/50/75 (mm)", np.percentile(dzs * 1e3, [25, 50, 75]).round(3))
print("truth dz at need px p25/50/75 (mm)",
      np.percentile([0], [50]) if not need.any() else None)
