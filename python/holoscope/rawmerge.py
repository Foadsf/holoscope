"""Raw noise model, photon transfer and burst merge: the twin of core/src/raw_merge.cpp.

Same algorithm and parameters; the core uses float32 grey images and the twin float64, so results agree to rounding,
not bit for bit (tests/test_raw.py compares them through the C ABI). See raw_merge.hpp for the method.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np


@dataclass
class NoiseModel:
    """var (DN^2) of a sample x DN above black at ISO s: shot(s) * x + read(s)."""
    shot_per_iso: float = 0.0
    read_per_iso2: float = 0.0
    read_floor: float = 0.0

    def shot(self, iso: float) -> float:
        return self.shot_per_iso * iso

    def read(self, iso: float) -> float:
        return self.read_per_iso2 * iso * iso + self.read_floor

    def valid(self) -> bool:
        return self.shot_per_iso > 0 and self.read_per_iso2 >= 0 and self.read_floor >= 0

    def to_json(self) -> dict:
        return {"shot_per_iso": self.shot_per_iso, "read_per_iso2": self.read_per_iso2, "read_floor": self.read_floor,
                "model": "var_DN2 = shot_per_iso*iso*x_DN + read_per_iso2*iso^2 + read_floor"}

    @staticmethod
    def from_json(d: dict) -> "NoiseModel":
        return NoiseModel(float(d["shot_per_iso"]), float(d["read_per_iso2"]), float(d["read_floor"]))


@dataclass
class RawFrame:
    data: np.ndarray            # (h, w) uint16
    black: tuple[float, float, float, float] = (0.0, 0.0, 0.0, 0.0)
    exposure_s: float = 0.0
    iso: int = 0


@dataclass
class MergeParams:
    ref: int = 0
    align: bool = True
    tile: int = 16
    search: int = 4
    coarse_levels: int = 3
    coarse_search: int = 8
    accept: float = 0.95
    z_full: float = 3.0
    z_zero: float = 5.0


@dataclass
class MergeStats:
    tiles_x: int = 0
    tiles_y: int = 0
    global_dx: list[int] = field(default_factory=list)
    global_dy: list[int] = field(default_factory=list)
    tile_dx: np.ndarray | None = None   # (frames, ty, tx)
    tile_dy: np.ndarray | None = None
    mean_weight: float = 1.0
    rejected_fraction: float = 0.0
    clipped_out: int = 0
    default_noise: bool = False


def black_map(black: tuple[float, ...], h: int, w: int) -> np.ndarray:
    b = np.asarray(black, dtype=np.float64).reshape(2, 2)
    return np.tile(b, (h // 2, w // 2))


# ----------------------------------------------------------------------------- photon transfer

def ptc_pair(a: RawFrame, b: RawFrame, white: int, tile: int) -> tuple[np.ndarray, np.ndarray]:
    """Per tile x tile block without a sample within 2 DN of white: mean above black (a) and var(a - k b) / (1 + k^2),
    k = mean(a) / mean(b) over the block (see raw_merge.hpp)."""
    h, w = a.data.shape
    by, bx = h // tile, w // tile
    A = a.data[: by * tile, : bx * tile].astype(np.float64)
    B = b.data[: by * tile, : bx * tile].astype(np.float64)
    clip = (a.data[: by * tile, : bx * tile] >= white - 2) | (b.data[: by * tile, : bx * tile] >= white - 2)
    A -= black_map(a.black, by * tile, bx * tile)
    B -= black_map(b.black, by * tile, bx * tile)

    def blocks(x: np.ndarray) -> np.ndarray:
        return x.reshape(by, tile, bx, tile).transpose(0, 2, 1, 3).reshape(by * bx, tile * tile)

    Ab, Bb, Cb = blocks(A), blocks(B), blocks(clip)
    keep = ~Cb.any(axis=1)
    Ab, Bb = Ab[keep], Bb[keep]
    n = tile * tile
    sa, sb = Ab.sum(axis=1), Bb.sum(axis=1)
    k = np.where((sa > 0) & (sb > 0), sa / np.where(sb > 0, sb, 1), 1.0)
    d = Ab - k[:, None] * Bb
    sd, sd2 = d.sum(axis=1), (d * d).sum(axis=1)
    vd = (sd2 - sd * sd / n) / (n - 1)
    return sa / n, vd / (1 + k * k)


def fit_ptc(mean: np.ndarray, var: np.ndarray, bins: int = 32) -> dict:
    """var = slope * mean + intercept on the medians of equal-count bins (weights 1 / var^2)."""
    n = min(len(mean), len(var))
    if n < 16:
        return {"slope": 0.0, "intercept": 0.0, "bins": 0, "rms_rel": 0.0}
    bins = max(2, min(bins, n // 8))
    order = np.argsort(np.asarray(mean[:n]), kind="stable")
    bm, bv = [], []
    for k in range(bins):
        lo, hi = n * k // bins, n * (k + 1) // bins
        bm.append(float(np.median(np.asarray(mean)[order[lo:hi]])))
        bv.append(float(np.median(np.asarray(var)[order[lo:hi]])))
    bm_a, bv_a = np.array(bm), np.array(bv)
    wgt = np.where(bv_a > 0, 1.0 / np.where(bv_a > 0, bv_a, 1) ** 2, 0.0)
    sw, sx, sy = wgt.sum(), (wgt * bm_a).sum(), (wgt * bv_a).sum()
    sxx, sxy = (wgt * bm_a * bm_a).sum(), (wgt * bm_a * bv_a).sum()
    det = sw * sxx - sx * sx
    if not det > 0:
        return {"slope": 0.0, "intercept": 0.0, "bins": 0, "rms_rel": 0.0}
    slope = (sw * sxy - sx * sy) / det
    icpt = (sy - slope * sx) / sw
    r = np.where(bv_a > 0, (bv_a - (slope * bm_a + icpt)) / np.where(bv_a > 0, bv_a, 1), 0.0)
    return {"slope": float(slope), "intercept": float(icpt), "bins": len(bm), "rms_rel": float(np.sqrt((r * r).mean()))}


def fit_noise_model(iso: list[float], slope: list[float], intercept: list[float]) -> NoiseModel:
    iso_a, s_a, i_a = (np.asarray(v, dtype=np.float64) for v in (iso, slope, intercept))
    m = NoiseModel()
    if len(iso_a) == 0:
        return m
    sxx = (iso_a * iso_a).sum()
    m.shot_per_iso = max(0.0, float((iso_a * s_a).sum() / sxx)) if sxx > 0 else 0.0
    x = iso_a * iso_a
    s1, sx, sy, sx2, sxy = float(len(x)), x.sum(), i_a.sum(), (x * x).sum(), (x * i_a).sum()
    det = s1 * sx2 - sx * sx
    r = (s1 * sxy - sx * sy) / det if det > 0 else 0.0
    q = (sy - r * sx) / s1 if det > 0 else sy / s1
    if r < 0:
        r, q = 0.0, sy / s1
    if q < 0:
        q, r = 0.0, (max(0.0, sxy / sx2) if sx2 > 0 else 0.0)
    m.read_per_iso2, m.read_floor = float(r), float(q)
    return m


# ----------------------------------------------------------------------------- alignment

def _down2(a: np.ndarray) -> np.ndarray:
    h, w = a.shape[0] // 2, a.shape[1] // 2
    a = a[: 2 * h, : 2 * w]
    return ((a[0::2, 0::2] + a[0::2, 1::2]) + (a[1::2, 0::2] + a[1::2, 1::2])) * 0.25


def _candidates(r: int) -> list[tuple[int, int]]:
    c = [(dx, dy) for dy in range(-r, r + 1) for dx in range(-r, r + 1)]
    return sorted(c, key=lambda d: (abs(d[0]) + abs(d[1]), d[1], d[0]))


def _region_cost(R: np.ndarray, F: np.ndarray, dx: int, dy: int, m: int, tau: float) -> float:
    h, w = R.shape
    y0, y1 = max(m, -dy), min(h - m, F.shape[0] - dy)
    x0, x1 = max(m, -dx), min(w - m, F.shape[1] - dx)
    if y1 <= y0 or x1 <= x0:
        return math.inf
    d = np.abs(F[y0 + dy: y1 + dy, x0 + dx: x1 + dx] - R[y0:y1, x0:x1])
    return float(np.minimum(d, tau).mean())


def _level_tau(R: np.ndarray, tau0: float, level: int) -> float:
    flat = R.ravel()
    step = max(1, flat.size // 65536)
    smp = np.sort(flat[::step])
    rng = float(smp[smp.size * 99 // 100] - smp[smp.size // 100]) if smp.size else 0.0
    return max(1e-3, tau0 / (1 << level), 0.25 * rng)


def _refine(Rp, Fp, taus, frm: int, sx: int, sy: int, r_from: int) -> tuple[int, int]:
    gx, gy = sx, sy
    for lv in range(frm, -1, -1):
        if lv != frm:
            gx, gy = 2 * gx, 2 * gy
        r = r_from if lv == frm else 1
        m = max(abs(gx), abs(gy)) + r
        best, bx, by = math.inf, gx, gy
        for cx, cy in _candidates(r):
            cost = _region_cost(Rp[lv], Fp[lv], gx + cx, gy + cy, m, taus[lv])
            if cost < best:
                best, bx, by = cost, gx + cx, gy + cy
        gx, gy = bx, by
    return gx, gy


def global_offset(Rp: list[np.ndarray], Fp: list[np.ndarray], coarse_search: int, tau0: float) -> tuple[int, int]:
    top = len(Rp) - 1
    taus = [_level_tau(Rp[lv], tau0, lv) for lv in range(top + 1)]
    r = max(1, min(coarse_search, min(Rp[top].shape) // 4))
    a = _refine(Rp, Fp, taus, top, 0, 0, r)
    b = _refine(Rp, Fp, taus, top, 0, 0, 1)
    best = a
    if a != b:
        m = max(abs(a[0]), abs(a[1]), abs(b[0]), abs(b[1]))
        ca = _region_cost(Rp[0], Fp[0], a[0], a[1], m, taus[0])
        cb = _region_cost(Rp[0], Fp[0], b[0], b[1], m, taus[0])
        best = a if ca < cb else b if cb < ca else (a if abs(a[0]) + abs(a[1]) <= abs(b[0]) + abs(b[1]) else b)
    if best != (0, 0):  # a shift is kept only if it lowers the cost by more than 2 % against no shift
        mm = max(abs(best[0]), abs(best[1]))
        c0 = _region_cost(Rp[0], Fp[0], 0, 0, mm, taus[0])
        cb_ = _region_cost(Rp[0], Fp[0], best[0], best[1], mm, taus[0])
        if not c0 - cb_ > 0.02 * c0:
            return (0, 0)
    return best


# ----------------------------------------------------------------------------- merge

def merge_raw(frames: list[RawFrame], white: int, nm: NoiseModel, p: MergeParams | None = None
              ) -> tuple[np.ndarray, np.ndarray, MergeStats]:
    """Merged image (h, w float64, DN above black in the reference exposure), clip mask, statistics."""
    p = p or MergeParams()
    nf = len(frames)
    h, w = frames[0].data.shape
    if nf < 1 or w < 4 or h < 4 or w % 2 or h % 2 or not 0 <= p.ref < nf:
        raise ValueError("bad merge arguments")
    default_noise = not nm.valid()

    def shot(iso: float) -> float:
        return 1.0 if default_noise else nm.shot(iso)

    def read(iso: float) -> float:
        return 4.0 if default_noise else nm.read(iso)

    rf = frames[p.ref]
    ref_e = rf.exposure_s * rf.iso
    gain = [(f.exposure_s * f.iso) / ref_e if ref_e > 0 and f.exposure_s * f.iso > 0 else 1.0 for f in frames]
    W0, H0 = w // 2, h // 2
    clip_at = white - 2

    G, C = [], []
    for f, g in zip(frames, gain):
        d = f.data.astype(np.float64)
        b = f.black
        s = ((d[0::2, 0::2] - b[0]) + (d[0::2, 1::2] - b[1])) + ((d[1::2, 0::2] - b[2]) + (d[1::2, 1::2] - b[3]))
        G.append(s * 0.25 / g)
        c = f.data >= clip_at
        C.append(c[0::2, 0::2] | c[0::2, 1::2] | c[1::2, 0::2] | c[1::2, 1::2])

    tx_n, ty_n = max(1, W0 // p.tile), max(1, H0 // p.tile)
    tdx = np.zeros((nf, ty_n, tx_n), dtype=np.int64)
    tdy = np.zeros((nf, ty_n, tx_n), dtype=np.int64)
    gdx, gdy = [0] * nf, [0] * nf
    if p.align and nf > 1:
        Rp = [G[p.ref]]
        for _ in range(p.coarse_levels):
            if Rp[-1].shape[1] < 32 or Rp[-1].shape[0] < 32:
                break
            Rp.append(_down2(Rp[-1]))
        cand = _candidates(p.search)
        R = Rp[0]
        for i in range(nf):
            if i == p.ref:
                continue
            Fp = [G[i]]
            while len(Fp) < len(Rp):
                Fp.append(_down2(Fp[-1]))
            Lm = max(0.0, float(R.mean()))
            gi, gr = gain[i], gain[p.ref]
            s0 = math.sqrt((shot(rf.iso) * Lm * gr + read(rf.iso)) / (4 * gr * gr)
                           + (shot(frames[i].iso) * Lm * gi + read(frames[i].iso)) / (4 * gi * gi))
            gx, gy = global_offset(Rp, Fp, p.coarse_search, 6.0 * s0)
            gdx[i], gdy[i] = gx, gy
            F = Fp[0]
            for ty in range(ty_n):
                for tx in range(tx_n):
                    x0, y0 = tx * p.tile, ty * p.tile
                    t = min(p.tile, W0 - x0, H0 - y0)
                    Rt = R[y0: y0 + t, x0: x0 + t]
                    # a reference clipped in the tile carries no position there: the tile keeps the global offset
                    if C[p.ref][y0: y0 + t, x0: x0 + t].any():
                        tdx[i, ty, tx], tdy[i, ty, tx] = gx, gy
                        continue

                    def sad(dx: int, dy: int) -> float:
                        if x0 + dx < 0 or y0 + dy < 0 or x0 + dx + t > W0 or y0 + dy + t > H0:
                            return math.inf
                        return float(np.abs(F[y0 + dy: y0 + dy + t, x0 + dx: x0 + dx + t] - Rt).sum())

                    sg = sad(gx, gy)
                    best, bx, by = math.inf, gx, gy
                    for cx, cy in cand:
                        s = sad(gx + cx, gy + cy)
                        if s < best:
                            best, bx, by = s, gx + cx, gy + cy
                    L = max(0.0, float(Rt.mean()))
                    sig = math.sqrt((shot(rf.iso) * L * gr + read(rf.iso)) / (4 * gr * gr)
                                    + (shot(frames[i].iso) * L * gi + read(frames[i].iso)) / (4 * gi * gi))
                    margin = 4.0 * math.sqrt(2.0) * math.sqrt(t * t * (1 - 2 / math.pi)) * sig
                    own = math.isfinite(sg) and best < p.accept * sg and sg - best > margin
                    tdx[i, ty, tx], tdy[i, ty, tx] = (bx, by) if own else (gx, gy)

    qy, qx = np.mgrid[0:H0, 0:W0]
    tyi, txi = np.minimum(qy // p.tile, ty_n - 1), np.minimum(qx // p.tile, tx_n - 1)
    off = [(tdx[i][tyi, txi], tdy[i][tyi, txi]) for i in range(nf)]

    # robustness weights per quad
    GR, CR = G[p.ref], C[p.ref]
    Wq = []
    wsum, wn, wzero = 0.0, 0, 0
    for i in range(nf):
        if i == p.ref:
            Wq.append(np.ones((H0, W0)))
            continue
        dx, dy = off[i]
        sx, sy = qx + dx, qy + dy
        inside = (sx >= 0) & (sy >= 0) & (sx < W0) & (sy < H0)
        sxc, syc = np.clip(sx, 0, W0 - 1), np.clip(sy, 0, H0 - 1)
        diff = np.where(inside, G[i][syc, sxc] - GR, 0.0)
        clipq = np.where(inside, CR | C[i][syc, sxc], False)
        s = np.zeros((H0, W0))
        n = np.zeros((H0, W0))
        cl = np.zeros((H0, W0), dtype=bool)
        # 3x3 neighbourhood: each neighbour uses its own tile offset, as in the core
        for oy in (-1, 0, 1):
            for ox in (-1, 0, 1):
                ys, xs = qy + oy, qx + ox
                valid = (ys >= 0) & (ys < H0) & (xs >= 0) & (xs < W0)
                ysc, xsc = np.clip(ys, 0, H0 - 1), np.clip(xs, 0, W0 - 1)
                v = valid & inside[ysc, xsc]
                s += np.where(v, diff[ysc, xsc], 0.0)
                n += v
                cl |= v & clipq[ysc, xsc]
        gi, gr = gain[i], gain[p.ref]
        L = np.maximum(0.0, GR)
        vr = (shot(rf.iso) * L * gr + read(rf.iso)) / (4 * gr * gr)
        vi = (shot(frames[i].iso) * L * gi + read(frames[i].iso)) / (4 * gi * gi)
        with np.errstate(divide="ignore", invalid="ignore"):
            z = np.abs(s / np.maximum(n, 1)) / np.sqrt((vr + vi) / np.maximum(n, 1))
        wgt = np.where(z <= p.z_full, 1.0, np.where(z >= p.z_zero, 0.0, (p.z_zero - z) / (p.z_zero - p.z_full)))
        wgt = np.where(cl, 1.0, wgt)
        wgt = np.where(n == 0, 0.0, wgt)
        wgt = wgt.astype(np.float32).astype(np.float64)
        Wq.append(wgt)
        wsum += float(wgt.sum())
        wn += wgt.size
        wzero += int((wgt == 0).sum())

    # per-sample merge
    yy, xx = np.mgrid[0:h, 0:w]
    sw = np.zeros((h, w))
    sy_acc = np.zeros((h, w))
    anchor_y = np.full((h, w), np.nan)
    anchor_g = np.full((h, w), -np.inf)
    samples = []
    for i, f in enumerate(frames):
        dx, dy = (np.zeros((H0, W0), dtype=np.int64),) * 2 if i == p.ref else off[i]
        dxr = np.repeat(np.repeat(dx, 2, axis=0), 2, axis=1)
        dyr = np.repeat(np.repeat(dy, 2, axis=0), 2, axis=1)
        sx, sy = xx + 2 * dxr, yy + 2 * dyr
        inside = (sx >= 0) & (sy >= 0) & (sx < w) & (sy < h)
        r = f.data[np.clip(sy, 0, h - 1), np.clip(sx, 0, w - 1)]
        wq = np.repeat(np.repeat(Wq[i], 2, axis=0), 2, axis=1)
        ok = inside & (r < clip_at) & (wq > 0)
        yv = (r.astype(np.float64) - black_map(f.black, h, w)) / gain[i]
        samples.append((ok, yv, wq, gain[i], f.iso))
        better = ok & (gain[i] > anchor_g)
        anchor_y = np.where(better, yv, anchor_y)
        anchor_g = np.where(better, gain[i], anchor_g)
    has = np.isfinite(anchor_y)
    yh = np.maximum(0.0, np.where(has, anchor_y, 0.0))
    for ok, yv, wq, g, iso in samples:
        v = (shot(iso) * yh * g + read(iso)) / (g * g)
        wt = np.where(ok, wq / v, 0.0)
        sw += wt
        sy_acc += wt * np.where(ok, yv, 0.0)
    shortest = int(np.argmin(gain))
    clip_level = (white - black_map(frames[shortest].black, h, w)) / gain[shortest]
    out = np.where(has, sy_acc / np.where(sw > 0, sw, 1), clip_level)
    st = MergeStats(tx_n, ty_n, gdx, gdy, tdx, tdy, wsum / wn if wn else 1.0, wzero / wn if wn else 0.0,
                    int((~has).sum()), default_noise)
    return out, ~has, st
