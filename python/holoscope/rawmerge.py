"""Raw noise model, photon transfer and burst merge: the twin of core/src/raw_merge.cpp.

The merge follows the core's integer definition (core/include/holoscope/raw_merge_plan.hpp), so the twin gives the
same values as the core's CPU and Vulkan paths, bit for bit (tests/test_raw.py compares them through the C ABI).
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
    # fixed by the integer definition: a tile leaves the global offset only below 0.95 of its SAD there and by more
    # than noise explains; robustness weight 1 up to 3 sigma, falling linearly to 0 at 5 sigma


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


# ----------------------------------------------------------------------------- integer merge (raw_merge_plan.hpp)

WEIGHT_ONE = 256


def llround(x: float) -> int:
    """C's llround: nearest integer, halves away from zero."""
    a = abs(x)
    r = math.floor(a)
    if a - r >= 0.5:
        r += 1
    return int(r) if x >= 0 else -int(r)


def rdiv(a, d):
    """a / d (d > 0) rounded half away from zero; ints or int64 arrays."""
    if isinstance(a, np.ndarray):
        d = np.asarray(d, dtype=np.int64)
        return np.where(a >= 0, (a + d // 2) // d, -((-a + d // 2) // d))
    return (a + d // 2) // d if a >= 0 else -((-a + d // 2) // d)


@dataclass
class Plan:
    nf: int
    w: int
    h: int
    W0: int
    H0: int
    white: int
    clip_at: int
    ref: int
    tile: int
    tx_n: int
    ty_n: int
    search: int
    coarse_levels: int
    coarse_search: int
    align: bool
    uniform: bool
    default_noise: bool
    gq: list[int]
    bq: list[list[int]]
    A16: list[int]
    B16: list[int]
    Ca: list[int]
    Cb: list[int]
    Sh: list[int]
    Rd: list[int]
    shortest: int
    clip_out: list[int]


def make_plan(frames: list[RawFrame], white: int, nm: NoiseModel, p: MergeParams) -> Plan:
    nf = len(frames)
    if nf < 1:
        raise ValueError("bad merge arguments: empty burst")
    shapes = {f.data.shape for f in frames}
    if len(shapes) != 1:
        raise ValueError(f"bad merge arguments: frames have different shapes {sorted(shapes)}")
    dtypes = {f.data.dtype for f in frames}
    if len(dtypes) != 1:
        raise ValueError(f"bad merge arguments: frames have different dtypes {sorted(dtypes, key=str)}")
    h, w = frames[0].data.shape
    if (w < 4 or h < 4 or w % 2 or h % 2 or not 0 <= p.ref < nf or p.tile < 2 or p.search < 0
            or p.coarse_levels < 0 or p.coarse_search < 0 or not 4 <= white <= 65535):
        raise ValueError("bad merge arguments")
    default_noise = not nm.valid()
    rf = frames[p.ref]
    ref_e = rf.exposure_s * rf.iso
    gq, bq, shot, read, gain = [], [], [], [], []
    uniform = True
    for i, f in enumerate(frames):
        e = f.exposure_s * f.iso
        g = 1.0 if i == p.ref or not (ref_e > 0 and e > 0) else e / ref_e
        q = llround(g * 65536.0)
        if q < 1024 or q > (1 << 21):
            raise ValueError("gain outside 1/64 .. 32")
        gq.append(q)
        gain.append(q / 65536.0)
        b = [llround(float(np.float32(v)) * 16.0) for v in f.black]  # the core keeps black levels as float32
        if any(v < 0 or v > 16 * white for v in b):
            raise ValueError("black level out of range")
        bq.append(b)
        shot.append(1.0 if default_noise else nm.shot(float(f.iso)))
        read.append(4.0 if default_noise else nm.read(float(f.iso)))
        if q != gq[0] or f.iso != frames[0].iso:
            uniform = False
    c_margin = 32.0 * (1.0 - 2.0 / 3.14159265358979323846)
    r = p.ref
    A16, B16, Ca, Cb, Sh, Rd = [], [], [], [], [], []
    shortest = 0
    for k in range(nf):
        gi, gr = gain[k], gain[r]
        a16 = llround(16.0 * 1024.0 * (read[r] / (gr * gr) + read[k] / (gi * gi)))
        b16 = llround(16.0 * 16.0 * (shot[r] / gr + shot[k] / gi))
        A16.append(a16)
        B16.append(b16)
        Ca.append(llround(c_margin * float(a16)))
        Cb.append(llround(c_margin * float(b16)))
        Sh.append(llround(shot[k] / gi * 4096.0))
        Rd.append(llround(read[k] / (gi * gi) * 65536.0))
        if gq[k] < gq[shortest]:
            shortest = k
    clip_out = [rdiv((16 * white - bq[shortest][ph]) * 65536, gq[shortest]) for ph in range(4)]
    W0, H0 = w // 2, h // 2
    return Plan(nf, w, h, W0, H0, white, white - 2, p.ref, p.tile, max(1, W0 // p.tile), max(1, H0 // p.tile),
                p.search, p.coarse_levels, p.coarse_search, p.align, uniform, default_noise, gq, bq, A16, B16, Ca, Cb,
                Sh, Rd, shortest, clip_out)


def grey(pl: Plan, f: RawFrame, i: int) -> tuple[np.ndarray, np.ndarray]:
    """G (H0, W0 int64, 1/64 DN of the quad mean in the reference exposure) and its clipped flags."""
    d = f.data.astype(np.int64)
    b = pl.bq[i]
    s = (16 * d[0::2, 0::2] - b[0]) + (16 * d[0::2, 1::2] - b[1]) + (16 * d[1::2, 0::2] - b[2]) + (16 * d[1::2, 1::2] - b[3])
    c = f.data >= pl.clip_at
    return rdiv(s * 65536, pl.gq[i]), c[0::2, 0::2] | c[0::2, 1::2] | c[1::2, 0::2] | c[1::2, 1::2]


def _down2(a: np.ndarray) -> np.ndarray:
    h, w = a.shape[0] // 2, a.shape[1] // 2
    a = a[: 2 * h, : 2 * w]
    return (a[0::2, 0::2] + a[0::2, 1::2] + a[1::2, 0::2] + a[1::2, 1::2] + 2) >> 2


def _candidates(r: int) -> list[tuple[int, int]]:
    c = [(dx, dy) for dy in range(-r, r + 1) for dx in range(-r, r + 1)]
    return sorted(c, key=lambda d: (abs(d[0]) + abs(d[1]), d[1], d[0]))


def _region_cost(R: np.ndarray, F: np.ndarray, dx: int, dy: int, m: int, tau: int) -> tuple[int, int]:
    """(sum of min(|F(x+dx, y+dy) - R(x, y)|, tau), count) over x in [m, w-m), y in [m, h-m) where F exists."""
    h, w = R.shape
    xa, xb = max(m, -dx), min(w - m, F.shape[1] - dx)
    ya, yb = max(m, -dy), min(h - m, F.shape[0] - dy)
    if xb <= xa or yb <= ya:
        return 0, 0
    d = np.abs(F[ya + dy: yb + dy, xa + dx: xb + dx] - R[ya:yb, xa:xb])
    return int(np.minimum(d, tau).sum()), (yb - ya) * (xb - xa)


def _less(a: tuple[int, int], b: tuple[int, int]) -> bool:
    if a[1] == 0:
        return False
    if b[1] == 0:
        return True
    return a[0] * b[1] < b[0] * a[1]


def _level_tau(R: np.ndarray, tau0: float, level: int) -> int:
    flat = R.ravel()
    step = max(1, flat.size // 65536)
    smp = np.sort(flat[::step])
    rng = int(smp[smp.size * 99 // 100] - smp[smp.size // 100]) if smp.size else 0
    return max(1, llround(tau0 / float(1 << level)), rng // 4)


def _refine(Rp, Fp, taus, frm: int, sx: int, sy: int, r_from: int) -> tuple[int, int]:
    gx, gy = sx, sy
    for lv in range(frm, -1, -1):
        if lv != frm:
            gx, gy = 2 * gx, 2 * gy
        r = r_from if lv == frm else 1
        m = max(abs(gx), abs(gy)) + r
        best, bx, by = (0, 0), gx, gy
        for cx, cy in _candidates(r):
            k = _region_cost(Rp[lv], Fp[lv], gx + cx, gy + cy, m, taus[lv])
            if _less(k, best):
                best, bx, by = k, gx + cx, gy + cy
        gx, gy = bx, by
    return gx, gy


def global_offset(pl: Plan, Gr: np.ndarray, Gi: np.ndarray, i: int) -> tuple[int, int]:
    Rp, Fp = [Gr], [Gi]
    for _ in range(pl.coarse_levels):
        if Rp[-1].shape[1] < 32 or Rp[-1].shape[0] < 32:
            break
        Rp.append(_down2(Rp[-1]))
    while len(Fp) < len(Rp):
        Fp.append(_down2(Fp[-1]))
    Lm = max(0.0, float(int(Gr.sum())) / float(Gr.size))
    tau0 = 6.0 * math.sqrt((float(pl.A16[i]) + float(pl.B16[i]) * Lm) / 16.0)
    top = len(Rp) - 1
    taus = [_level_tau(Rp[lv], tau0, lv) for lv in range(top + 1)]
    r = max(1, min(pl.coarse_search, min(Rp[top].shape[1], Rp[top].shape[0]) // 4))
    a = _refine(Rp, Fp, taus, top, 0, 0, r)
    b = _refine(Rp, Fp, taus, top, 0, 0, 1)
    best = a
    if a != b:
        m = max(abs(a[0]), abs(a[1]), abs(b[0]), abs(b[1]))
        ca = _region_cost(Rp[0], Fp[0], a[0], a[1], m, taus[0])
        cb = _region_cost(Rp[0], Fp[0], b[0], b[1], m, taus[0])
        best = a if _less(ca, cb) else b if _less(cb, ca) else (
            a if abs(a[0]) + abs(a[1]) <= abs(b[0]) + abs(b[1]) else b)
    if best != (0, 0):  # a shift must lower the cost by more than 2 % against no shift: 49 c0 > 50 c, exactly
        mm = max(abs(best[0]), abs(best[1]))
        c0 = _region_cost(Rp[0], Fp[0], 0, 0, mm, taus[0])
        cb_ = _region_cost(Rp[0], Fp[0], best[0], best[1], mm, taus[0])
        if not (c0[1] and cb_[1] and 50 * cb_[0] * c0[1] < 49 * c0[0] * cb_[1]):
            return (0, 0)
    return best


def _tile_sad(F: np.ndarray, Rt: np.ndarray, x0: int, y0: int, dx: int, dy: int) -> int:
    """SAD of the reference tile Rt (at x0, y0) against F shifted by (dx, dy); -1 when the shift leaves F."""
    t = Rt.shape[0]
    if x0 + dx < 0 or y0 + dy < 0 or x0 + dx + t > F.shape[1] or y0 + dy + t > F.shape[0]:
        return -1
    return int(np.abs(F[y0 + dy: y0 + dy + t, x0 + dx: x0 + dx + t] - Rt).sum())


def tile_offsets(pl: Plan, Gr: np.ndarray, Cr: np.ndarray, Gi: np.ndarray, i: int, go: tuple[int, int]
                 ) -> tuple[np.ndarray, np.ndarray]:
    """Per-tile offsets (ty_n, tx_n) of frame i around the global offset go."""
    tdx = np.full((pl.ty_n, pl.tx_n), go[0], dtype=np.int64)
    tdy = np.full((pl.ty_n, pl.tx_n), go[1], dtype=np.int64)
    for ty in range(pl.ty_n):
        for tx in range(pl.tx_n):
            x0, y0 = tx * pl.tile, ty * pl.tile
            t = min(pl.tile, pl.W0 - x0, pl.H0 - y0)
            if Cr[y0: y0 + t, x0: x0 + t].any():  # a clipped reference carries no position: keep the global offset
                continue
            Rt = Gr[y0: y0 + t, x0: x0 + t]
            lsum = int(Rt.sum())
            sg = _tile_sad(Gi, Rt, x0, y0, go[0], go[1])
            if sg < 0:
                continue
            best, bx, by = -1, go[0], go[1]
            for cx, cy in _candidates(pl.search):
                s = _tile_sad(Gi, Rt, x0, y0, go[0] + cx, go[1] + cy)
                if s >= 0 and (best < 0 or s < best):
                    best, bx, by = s, go[0] + cx, go[1] + cy
            if best < 0 or not 20 * best < 19 * sg:
                continue
            d = sg - best
            # exact, as the core's 128-bit comparison (issue #80: both sides pass 2^64)
            if 16 * d * d > pl.Ca[i] * (t * t) + pl.Cb[i] * max(0, lsum):
                tdx[ty, tx], tdy[ty, tx] = bx, by
    return tdx, tdy


_M32 = np.uint64(0xFFFFFFFF)
_S32 = np.uint64(32)


def _mul128(a: np.ndarray, b: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """a * b for uint64 arrays as (hi, lo) uint64 words: the core's mul_u64."""
    a0, a1, b0, b1 = a & _M32, a >> _S32, b & _M32, b >> _S32
    p00, p01, p10, p11 = a0 * b0, a0 * b1, a1 * b0, a1 * b1
    mid = (p00 >> _S32) + (p01 & _M32) + (p10 & _M32)
    return p11 + (p01 >> _S32) + (p10 >> _S32) + (mid >> _S32), (p00 & _M32) | (mid << _S32)


def _less128(x: tuple[np.ndarray, np.ndarray], y: tuple[np.ndarray, np.ndarray]) -> np.ndarray:
    return (x[0] < y[0]) | ((x[0] == y[0]) & (x[1] < y[1]))


def _weight_q8(S: np.ndarray, n: np.ndarray, V16: np.ndarray) -> np.ndarray:
    """The core's weight_q8, vectorised: every comparison product against product, exact in 128 bits (issue #80)."""
    with np.errstate(over="ignore"):
        a = np.abs(S).astype(np.uint64)
        v = np.maximum(V16, 0).astype(np.uint64)
        un = n.astype(np.uint64)
        s16 = _mul128(a * np.uint64(4), a * np.uint64(4))
        full = ~_less128(_mul128(un * np.uint64(9), v), s16)
        zero = ~_less128(s16, _mul128(un * np.uint64(25), v))
        rhs = _mul128(a * np.uint64(512), a * np.uint64(512))
        lo = np.full(S.shape, 384, dtype=np.uint64)
        hi = np.full(S.shape, 639, dtype=np.uint64)
        for _ in range(9):
            go = lo < hi
            mid = (lo + hi + np.uint64(1)) // np.uint64(2)
            ok = ~_less128(rhs, _mul128(mid * mid * un, v))
            lo = np.where(go & ok, mid, lo)
            hi = np.where(go & ~ok, mid - np.uint64(1), hi)
    w = np.where(full, WEIGHT_ONE, np.where(zero, 0, 640 - lo.astype(np.int64)))
    w = np.where(V16 <= 0, np.where(a == 0, WEIGHT_ONE, 0), w)
    return np.where(n == 0, 0, w).astype(np.int64)


def weights(pl: Plan, Gr, Cr, Gi, Ci, i: int, tdx: np.ndarray, tdy: np.ndarray) -> np.ndarray:
    """Robustness weights (H0, W0, Q8) of frame i."""
    H0, W0 = pl.H0, pl.W0
    if i == pl.ref:
        return np.full((H0, W0), WEIGHT_ONE, dtype=np.int64)
    qy, qx = np.mgrid[0:H0, 0:W0]
    ty, tx = np.minimum(qy // pl.tile, pl.ty_n - 1), np.minimum(qx // pl.tile, pl.tx_n - 1)
    sx, sy = qx + tdx[ty, tx], qy + tdy[ty, tx]
    V = (sx >= 0) & (sy >= 0) & (sx < W0) & (sy < H0)
    sxc, syc = np.clip(sx, 0, W0 - 1), np.clip(sy, 0, H0 - 1)
    K = V & (Cr | Ci[syc, sxc])
    D = np.where(V, Gi[syc, sxc] - Gr, 0)
    Vp = np.pad(V, 1)
    Kp = np.pad(K, 1)
    Dp = np.pad(D, 1)
    S = np.zeros((H0, W0), dtype=np.int64)
    n = np.zeros((H0, W0), dtype=np.int64)
    cl = np.zeros((H0, W0), dtype=bool)
    for oy in (0, 1, 2):
        for ox in (0, 1, 2):
            S += Dp[oy: oy + H0, ox: ox + W0]
            n += Vp[oy: oy + H0, ox: ox + W0]
            cl |= Kp[oy: oy + H0, ox: ox + W0]
    V16 = pl.A16[i] + pl.B16[i] * np.maximum(0, Gr)
    w = _weight_q8(S, n, V16)
    return np.where((n > 0) & cl, WEIGHT_ONE, w)


def sample_merge(pl: Plan, frames: list[RawFrame], tdx: np.ndarray, tdy: np.ndarray, W: list[np.ndarray]
                 ) -> tuple[np.ndarray, np.ndarray]:
    """Merged samples (h, w int64, 1/16 DN) and the clip mask. tdx/tdy: (nf, ty_n, tx_n)."""
    h, w = pl.h, pl.w
    yy, xx = np.mgrid[0:h, 0:w]
    qy, qx = yy // 2, xx // 2
    ph = ((yy & 1) << 1) | (xx & 1)
    ty, tx = np.minimum(qy // pl.tile, pl.ty_n - 1), np.minimum(qx // pl.tile, pl.tx_n - 1)
    oks, Ys, wvs = [], [], []
    anchor = np.full((h, w), -1, dtype=np.int64)
    anchor_g = np.zeros((h, w), dtype=np.int64)
    for i, f in enumerate(frames):
        dx = np.zeros_like(xx) if i == pl.ref else tdx[i][ty, tx]
        dy = np.zeros_like(yy) if i == pl.ref else tdy[i][ty, tx]
        sx, sy = xx + 2 * dx, yy + 2 * dy
        inside = (sx >= 0) & (sy >= 0) & (sx < w) & (sy < h)
        r = f.data[np.clip(sy, 0, h - 1), np.clip(sx, 0, w - 1)].astype(np.int64)
        wv = W[i][qy, qx]
        ok = inside & (r < pl.clip_at) & (wv > 0)
        b = np.asarray(pl.bq[i], dtype=np.int64)[ph]
        Y = rdiv((16 * r - b) * 65536, pl.gq[i])
        better = ok & ((anchor < 0) | (pl.gq[i] > anchor_g))
        anchor = np.where(better, i, anchor)
        anchor_g = np.where(better, pl.gq[i], anchor_g)
        oks.append(ok)
        Ys.append(Y)
        wvs.append(np.where(ok, wv, 0))
    has = anchor >= 0
    if pl.uniform:
        num = sum(wv * np.where(ok, Y, 0) for ok, Y, wv in zip(oks, Ys, wvs))
        den = sum(wvs)
        q = rdiv(num, np.where(has, den, 1))
    else:
        ya = np.zeros((h, w), dtype=np.int64)
        for i in range(pl.nf):
            ya = np.where(anchor == i, Ys[i], ya)
        yh = np.maximum(0, ya).astype(np.uint64)
        vq = [np.uint64(pl.Sh[i]) * yh + np.uint64(pl.Rd[i]) for i in range(pl.nf)]
        vmax = np.zeros((h, w), dtype=np.uint64)
        for ok, v in zip(oks, vq):
            vmax = np.where(ok, np.maximum(vmax, v), vmax)
        sh = np.zeros((h, w), dtype=np.uint64)
        while True:
            more = (vmax >> sh) >= np.uint64(1 << 16)
            if not more.any():
                break
            sh += more.astype(np.uint64)
        # summed above each pixel's smallest usable sample, in 128 bits (hi, lo), as the core (issue #80)
        ymin = np.zeros((h, w), dtype=np.int64)
        first = np.ones((h, w), dtype=bool)
        for ok, Y in zip(oks, Ys):
            ymin = np.where(ok & (first | (Y < ymin)), Y, ymin)
            first &= ~ok
        num_hi = np.zeros((h, w), dtype=np.uint64)
        num_lo = np.zeros((h, w), dtype=np.uint64)
        den = np.zeros((h, w), dtype=np.uint64)
        for ok, Y, wv, v in zip(oks, Ys, wvs, vq):
            inv = np.uint64(1 << 27) // np.maximum(np.uint64(1), v >> sh)
            wt = np.where(ok, wv.astype(np.uint64) * inv, np.uint64(0))
            th, tl = _mul128(wt, np.where(ok, Y - ymin, 0).astype(np.uint64))
            with np.errstate(over="ignore"):
                lo2 = num_lo + tl
            num_hi = num_hi + th + (lo2 < num_lo).astype(np.uint64)
            num_lo = lo2
            den += wt
        den1 = np.where(has, den, np.uint64(1))
        half = den1 // np.uint64(2)
        with np.errstate(over="ignore"):
            lo2 = num_lo + half
        num_hi = num_hi + (lo2 < num_lo).astype(np.uint64)
        q = (lo2 // den1).astype(np.int64)
        big = num_hi != 0
        if big.any():  # past 2^64: exact with Python integers, rare
            qb = [(int(hh) << 64 | int(ll)) // int(dd) for hh, ll, dd in zip(num_hi[big], lo2[big], den1[big])]
            q[big] = np.asarray(qb, dtype=np.int64)
        q = q + ymin
    co = np.asarray(pl.clip_out, dtype=np.int64)[ph]
    return np.where(has, q, co), ~has


def merge_raw(frames: list[RawFrame], white: int, nm: NoiseModel, p: MergeParams | None = None
              ) -> tuple[np.ndarray, np.ndarray, MergeStats]:
    """Merged image (h, w float64 in steps of 1/16 DN above black in the reference exposure), clip mask, statistics:
    the same values as the core's merge_raw (and its Vulkan path)."""
    p = p or MergeParams()
    pl = make_plan(frames, white, nm, p)
    nf = pl.nf
    GC = [grey(pl, f, i) for i, f in enumerate(frames)]
    G, C = [g for g, _ in GC], [c for _, c in GC]
    tdx = np.zeros((nf, pl.ty_n, pl.tx_n), dtype=np.int64)
    tdy = np.zeros((nf, pl.ty_n, pl.tx_n), dtype=np.int64)
    gdx, gdy = [0] * nf, [0] * nf
    r = pl.ref
    if pl.align and nf > 1:
        for i in range(nf):
            if i == r:
                continue
            go = global_offset(pl, G[r], G[i], i)
            gdx[i], gdy[i] = go
            tdx[i], tdy[i] = tile_offsets(pl, G[r], C[r], G[i], i, go)
    W = [weights(pl, G[r], C[r], G[i], C[i], i, tdx[i], tdy[i]) for i in range(nf)]
    q, clip = sample_merge(pl, frames, tdx, tdy, W)
    ws = sum(int(W[i].sum()) for i in range(nf) if i != r)
    wz = sum(int((W[i] == 0).sum()) for i in range(nf) if i != r)
    wn = (nf - 1) * pl.W0 * pl.H0
    st = MergeStats(pl.tx_n, pl.ty_n, gdx, gdy, tdx, tdy, ws / (WEIGHT_ONE * wn) if wn else 1.0,
                    wz / wn if wn else 0.0, int(clip.sum()), pl.default_noise)
    return q.astype(np.float64) / 16.0, clip, st