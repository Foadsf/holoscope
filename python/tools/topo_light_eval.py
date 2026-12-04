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
# sign: uphill must point toward the source. The truth height, smoothed over 5 x 5 px, has its gradient at the start
# pointing uphill; the detector claims the higher side lies toward the source, so the gradient . (-d) must be > 0.
# (A label-based test fails on mixed pixels: the edge runs through the start pixel, which a majority label puts on
# the higher side although the shadow begins inside it.)
zs = L._box(z, 2)
gy, gx = np.gradient(zs)
ok_sign, n_sign = 0, 0
for k, s in sh.items():
    ys, xs = np.nonzero(s.start & dil(edge))
    up = -(gx[ys, xs] * s.direction[0] + gy[ys, xs] * s.direction[1])
    tw = getattr(s, "toward", None)  # a per-start sign, if the detector gives one; else "toward the source"
    claim = tw[ys, xs] if tw is not None else np.ones(len(ys), bool)
    n_sign += len(ys)
    ok_sign += int(((up > 0) == claim).sum())
print(f"need {need.sum()} det {det.sum()} recall {rec:.3f} precision {prec:.3f} "
      f"sign {ok_sign / max(n_sign, 1):.3f}")
# shadow heights against the truth step at each start: the highest truth surface within 3 px toward the source, minus
# the start's own height (the start is on the low side)
for k, s in sh.items():
    m = s.start & np.isfinite(s.area_px) & dil(need)
    ys, xs = np.nonzero(m)
    if not len(ys):
        continue
    b = np.linalg.norm(rig.sources[k][:2])
    est = L.step_from_shadow(s.area_px[ys, xs], b, rig.z0, rig.f_px)
    tow = [(dy, dx) for dy in range(-3, 4) for dx in range(-3, 4)
           if dy * dy + dx * dx <= 9 and -(dx * s.direction[0] + dy * s.direction[1]) > 0.3]
    tru = np.array([max(z[min(max(y + dy, 0), H - 1), min(max(x + dx, 0), W - 1)] for dy, dx in tow) - z[y, x]
                    for y, x in zip(ys, xs)])
    Ts = L.shadow_tolerance(rig.z0, rig.f_px, b, np.median(tru))
    r = est - tru
    print(f"{k} n {len(ys)} step est-truth median {np.median(r) * 1e3:+.3f} mm,"
          f" robust sd {L._robust_sd(r) * 1e3:.3f} mm,"
          f" truth median {np.median(tru) * 1e3:.3f} mm, T_s {Ts * 1e3:.3f} mm,"
          f" within T_s {np.mean(np.abs(r) <= Ts):.2f}")