"""Score a rendered light-twin bench (G-TOPO-TWIN-4 parts 2 and 3; twin only).

    python python/tools/topo_light_eval.py RENDER.npz [DEPTH SEED]

DEPTH (dff or mv) selects method B, the edge sign from that depth input (light_synth.depth_observation, errors seeded
by SEED); without it the sign is method A's (higher toward the source).
"""
import sys

import numpy as np

from holoscope.topo import light as L
from holoscope.topo import light_synth as S


def dil(m, r=2):
    return L._box(m.astype(float), r) > 0


def evaluate(d, rig=None, det_sources=None, depth=None, depth_seed=0) -> dict:
    """rig: the sources the scene was rendered with (truth); det_sources: the positions the detector is told (default
    the same; the swapped-source control passes others)."""
    rig = rig or S.Rig()
    det_sources = det_sources or rig.sources
    U = d["unlit"].astype(float)
    z, lab = d["z"], d["label"]
    t = S.edge_truth(None, z, lab)
    edge, higher = t["edge"], t["higher"]
    low = edge & ~higher
    H, W = z.shape
    # predicted shadow per low-side truth pixel, per source
    pred_k = {k: np.zeros(z.shape) for k in rig.sources}
    for dy, dx in ((0, 1), (0, -1), (1, 0), (-1, 0)):
        nb = np.roll(np.roll(z, -dy, 0), -dx, 1)  # neighbour at (y+dy, x+dx)
        nbh = np.roll(np.roll(higher, -dy, 0), -dx, 1)
        dz = nb - z
        for k, b in rig.sources.items():
            toward = b[0] * dx + b[1] * dy  # the higher neighbour lies toward the source
            w = rig.f_px * max(toward, 0) * dz / rig.z0 ** 2
            pred_k[k] = np.where(low & nbh & (dz > 0), np.maximum(pred_k[k], w), pred_k[k])
    pred = np.maximum.reduce(list(pred_k.values()))
    need = low & (pred >= 0.1)
    sh = {k: L.shadows(L.q_map(d[k], U), det_sources[k]) for k in rig.sources}
    det = L.depth_edges(sh)["edge"]
    out = {}
    if depth:
        obs = S.depth_observation(z, np.random.default_rng(depth_seed), depth, rig.z0)
        out["method_b"] = {"depth": depth, "seed": depth_seed,
                           **L.sign_from_depth(sh, obs["height"], obs["cx"], obs["cy"], obs["valid"])}
    rec = (need & dil(det)).sum() / max(need.sum(), 1)
    prec = (det & dil(edge)).sum() / max(det.sum(), 1)
    # sign: uphill must point toward the source. The truth height, smoothed over 5 x 5 px, has its gradient at the
    # start pointing uphill; the detector claims the higher side lies toward the source, so the gradient . (-d) must be
    # > 0. (A label-based test fails on mixed pixels: the edge runs through the start pixel, which a majority label puts
    # on the higher side although the shadow begins inside it.) Scored, as the gate says, on edges whose predicted
    # shadow is at least 0.1 px: for each source's starts, those of that source (an edge parallel to the source
    # direction casts no shadow along it, its uphill component along the direction is ~0 and its sign is undefined).
    # The sign over every matched start, which the evaluator scored up to the method-A held-out run, is kept as
    # sign_all. The truth direction is the true source's, whatever the detector was told.
    zs = L._box(z, 2)
    gy, gx = np.gradient(zs)
    # pred_k comes from the rendered truth (heights, which side is higher) and the true source positions only, never
    # from the detector's output or the positions it was told.
    ok_sign = n_sign = ok_all = n_all = 0
    per_source = {}
    for k, s in sh.items():
        dt = -np.asarray(rig.sources[k][:2], float)
        dt /= np.linalg.norm(dt)
        tw = s.toward  # a per-start sign from method B; None: method A, "toward the source the detector was told"
        in_scope = dil(pred_k[k] >= 0.1)
        ps = {}
        for scope in ("need", "all"):
            ys, xs = np.nonzero(s.start & (in_scope if scope == "need" else dil(edge)))
            up = -(gx[ys, xs] * dt[0] + gy[ys, xs] * dt[1])  # > 0: uphill toward the true source
            claim = tw[ys, xs] if tw is not None else np.ones(len(ys), bool)
            claim = claim == (float(np.dot(s.direction, dt)) > 0)  # told the opposite side: the claim is mirrored
            right = int(((up > 0) == claim).sum())
            ps[scope] = (len(ys), right)
            if scope == "need":
                n_sign, ok_sign = n_sign + len(ys), ok_sign + right
            else:
                n_all, ok_all = n_all + len(ys), ok_all + right
        excl = int((s.start & dil(edge) & ~in_scope).sum())  # matched starts the gate's scope leaves out
        per_source[k] = {"sign": ps["need"][1] / max(ps["need"][0], 1), "starts_in_scope": ps["need"][0],
                         "sign_all": ps["all"][1] / max(ps["all"][0], 1), "starts_matched": ps["all"][0],
                         "excluded": excl, "excluded_share": excl / max(ps["all"][0], 1)}
    out.update({"need_px": int(need.sum()), "detected_px": int(det.sum()), "recall": float(rec),
                "precision": float(prec), "sign": ok_sign / max(n_sign, 1), "sign_n": n_sign,
                "sign_all": ok_all / max(n_all, 1), "sign_per_source": per_source})
    # Shadow heights against the truth step at each start. The truth is the plateau step, the "rendered step" of the
    # gate: the highest truth height within 3 px toward the true source minus the lowest within 3 px away from it. The
    # old truth (minus the start pixel's own height, which on a mixed edge pixel understates the step) is kept as
    # bias_start_pixel_truth_mm. The estimate uses the position the detector was told (the true one unless a control).
    heights, segs = {}, {}
    cl =(lambda y, x: (min(max(y, 0), H - 1), min(max(x, 0), W - 1)))
    for k, s in sh.items():
        m = s.start & np.isfinite(s.area_px) & dil(need)
        ys, xs = np.nonzero(m)
        if not len(ys):
            continue
        b = np.linalg.norm(rig.sources[k][:2])
        b_told = np.linalg.norm(np.asarray(det_sources[k])[:2])
        est = L.step_from_shadow(s.area_px[ys, xs], b_told, rig.z0, rig.f_px)
        dt = -np.asarray(rig.sources[k][:2], float)
        dt /= np.linalg.norm(dt)
        tow = [(dy, dx) for dy in range(-3, 4) for dx in range(-3, 4)
               if dy * dy + dx * dx <= 9 and -(dx * dt[0] + dy * dt[1]) > 0.3]
        awy = [(dy, dx) for dy in range(-3, 4) for dx in range(-3, 4)
               if dy * dy + dx * dx <= 9 and (dx * dt[0] + dy * dt[1]) >= 0.0]
        hi = np.array([max(z[cl(y + dy, x + dx)] for dy, dx in tow) for y, x in zip(ys, xs)])
        tru = hi - np.array([min(z[cl(y + dy, x + dx)] for dy, dx in awy) for y, x in zip(ys, xs)])
        old = hi - z[ys, xs]
        Ts = L.shadow_tolerance(rig.z0, rig.f_px, b, np.median(tru))
        r = est - tru
        heights[k] = {"starts": int(len(ys)), "bias_median_mm": float(np.median(r) * 1e3),
                      "robust_sd_mm": float(L._robust_sd(r) * 1e3), "truth_median_mm": float(np.median(tru) * 1e3),
                      "T_s_mm": float(Ts * 1e3), "within_T_s_fraction": float(np.mean(np.abs(r) <= Ts)),
                      "truth": "plateau step", "bias_start_pixel_truth_mm": float(np.median(est - old) * 1e3)}
        segs[k] = segments(low & (pred_k[k] >= 0.1), ys, xs, est, tru, rig.z0, rig.f_px, b)
    out["shadow_height_per_start"] = heights
    out["shadow_height_per_segment"] = segs
    return out


def _label8(m: np.ndarray) -> tuple[np.ndarray, int]:
    """8-connected components of a boolean mask (numpy only)."""
    lab = np.zeros(m.shape, int)
    H, W = m.shape
    n = 0
    for y0, x0 in zip(*np.nonzero(m)):
        if lab[y0, x0]:
            continue
        n += 1
        lab[y0, x0] = n
        stack = [(y0, x0)]
        while stack:
            y, x = stack.pop()
            for dy in (-1, 0, 1):
                for dx in (-1, 0, 1):
                    v, u = y + dy, x + dx
                    if 0 <= v < H and 0 <= u < W and m[v, u] and not lab[v, u]:
                        lab[v, u] = n
                        stack.append((v, u))
    return lab, n


def _nearest(seg_id: np.ndarray, scope: np.ndarray, y: int, x: int, r: int = 2) -> int:
    """Segment of the nearest in-scope pixel within r px (Euclidean; ties to the first in scan order), -1 if none."""
    H, W = scope.shape
    best, bid = r * r + 1, -1
    for v in range(max(y - r, 0), min(y + r + 1, H)):
        for u in range(max(x - r, 0), min(x + r + 1, W)):
            d2 = (v - y) ** 2 + (u - x) ** 2
            if scope[v, u] and d2 < best:
                best, bid = d2, int(seg_id[v, u])
    return bid


SEG_PX = 100  # G-TOPO-SHADOW-1's segment length (px of edge)
SEG_MIN_STARTS = 10  # a segment with fewer scored starts has no height and fails


def segments(scope, ys, xs, est, tru, z0, f_px, b) -> dict:
    """TWIN-4 part (3) per segment (docs/gates/TOPO.md, per-segment addendum). The segments are cut from the truth: each
    8-connected piece of in-scope low-side edge (predicted shadow from the true source at least 0.1 px) at least SEG_PX
    long along its principal axis is cut into floor(length / SEG_PX) equal segments. Each scored start goes to the
    segment of the nearest in-scope truth pixel (within 2 px, as the matching). A segment's height is the median of its
    starts' estimates, its truth the median of their plateau steps; it passes if they differ by at most its T_s and it
    has at least SEG_MIN_STARTS starts."""
    lab, n = _label8(scope)
    seg_id = np.full(scope.shape, -1)
    rows = []
    for c in range(1, n + 1):
        py, px = np.nonzero(lab == c)
        P = np.stack([px, py], 1).astype(float)
        mu = P.mean(0)
        _, _, vt = np.linalg.svd(P - mu, full_matrices=False)
        t = (P - mu) @ vt[0]
        length = float(t.max() - t.min())
        if length < SEG_PX:
            continue
        m = int(length // SEG_PX)
        idx = np.minimum(((t - t.min()) / length * m).astype(int), m - 1)
        for j in range(m):
            seg_id[py[idx == j], px[idx == j]] = len(rows)
            sel = idx == j
            rows.append({"component": c, "index": j, "length_px": length / m,
                         "x_px": float(px[sel].mean()), "y_px": float(py[sel].mean())})
    sid = np.array([_nearest(seg_id, scope, y, x) for y, x in zip(ys, xs)], int).reshape(-1)
    n_pass = 0
    for i, r in enumerate(rows):
        s = sid == i
        r["starts"] = int(s.sum())
        if r["starts"] >= SEG_MIN_STARTS:
            h, tr = float(np.median(est[s])), float(np.median(tru[s]))
            Ts = float(L.shadow_tolerance(z0, f_px, b, tr))
            r.update({"height_mm": h * 1e3, "truth_mm": tr * 1e3, "diff_mm": (h - tr) * 1e3, "T_s_mm": Ts * 1e3,
                      "pass": abs(h - tr) <= Ts})
        else:
            r["pass"] = False
        n_pass += r["pass"]
    return {"segments": rows, "n_segments": len(rows), "n_pass": n_pass,
            "starts_unassigned": int((sid < 0).sum()), "pass": bool(rows) and n_pass == len(rows)}


def main() -> None:
    d = np.load(sys.argv[1])
    depth = sys.argv[2] if len(sys.argv) > 2 else None
    r = evaluate(d, depth=depth, depth_seed=int(sys.argv[3]) if len(sys.argv) > 3 else 0)
    if depth:
        print("method B", r["method_b"])
    print(f"need {r['need_px']} det {r['detected_px']} recall {r['recall']:.3f} precision {r['precision']:.3f} "
          f"sign {r['sign']:.3f} sign_n {r['sign_n']} sign_all {r['sign_all']:.3f}")
    for k, v in r["shadow_height_per_start"].items():
        print(f"{k} n {v['starts']} step est-truth median {v['bias_median_mm']:+.3f} mm,"
              f" robust sd {v['robust_sd_mm']:.3f} mm, truth median {v['truth_median_mm']:.3f} mm,"
              f" T_s {v['T_s_mm']:.3f} mm, within T_s {v['within_T_s_fraction']:.2f}")


if __name__ == "__main__":
    main()
