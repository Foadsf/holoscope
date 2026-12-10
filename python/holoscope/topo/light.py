"""Shape from light with rear sources at known positions and a static phone (docs/gates/TOPO.md, "Light").

Frames are linear (RAW-like): an unlit frame I0 (room light only) and one frame per source k (room plus source k), at
the same exposure and pose. The room fills every source's shadows, so q_k = (I_k - I0) / I0 is free of albedo on a
Lambertian surface and a cast shadow of source k is a dip in q_k. A shadow is stereo between the source and the lens:
a step dz at distance z, lit by a source offset b from the lens, casts a shadow whose length along the image direction
of b is f_px * |b| * dz / z^2 pixels, whatever the edge's orientation; it can be far below a pixel and still be
measured, as the area of the dip (a blur moves light about but keeps the area). Nothing here assumes flat or flush
parts: each edge gives its own step. numpy only.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np


def _box(a: np.ndarray, r: int) -> np.ndarray:
    """Mean over a (2r+1)^2 window, edges replicated (cumulative sums: O(1) per pixel)."""
    p = np.pad(a.astype(np.float64), r + 1, mode="edge")
    c = p.cumsum(0).cumsum(1)
    k = 2 * r + 1
    s = c[k:, k:] - c[:-k, k:] - c[k:, :-k] + c[:-k, :-k]
    return s[:a.shape[0], :a.shape[1]] / (k * k)


def _robust_sd(x: np.ndarray) -> float:
    x = x[np.isfinite(x)]
    return float(1.4826 * np.median(np.abs(x - np.median(x)))) if x.size else float("nan")


def _sample(a: np.ndarray, x: np.ndarray, y: np.ndarray) -> np.ndarray:
    h, w = a.shape
    x = np.clip(x, 0, w - 1.001)
    y = np.clip(y, 0, h - 1.001)
    i, j = np.floor(y).astype(int), np.floor(x).astype(int)
    fy, fx = y - i, x - j
    return (a[i, j] * (1 - fx) + a[i, j + 1] * fx) * (1 - fy) + (a[i + 1, j] * (1 - fx) + a[i + 1, j + 1] * fx) * fy


class QMap(np.ndarray):
    """q (an ndarray) that remembers the unlit frame it was made from: the unlit frame tells where the surface is dark
    (ink), and there q is not albedo-free (see paper_floor)."""
    unlit: np.ndarray | None = None

    def __array_finalize__(self, obj) -> None:
        self.unlit = getattr(obj, "unlit", None)


def q_map(lit: np.ndarray, unlit: np.ndarray, min_unlit: float = 20.0, sat: float = 4000.0) -> np.ndarray:
    """(lit - unlit) / unlit, NaN where unlit is too dark or lit is saturated. The result carries `unlit`."""
    L, U = lit.astype(np.float64), unlit.astype(np.float64)
    q = (L - U) / np.maximum(U, 1e-9)
    q[(U < min_unlit) | (L >= sat)] = np.nan
    out = q.view(QMap)
    out.unlit = U
    return out


def ratio_suppression(i1: np.ndarray, i2: np.ndarray, unlit: np.ndarray, ink: np.ndarray, paper: np.ndarray) -> dict:
    """G-TOPO-RATIO-1's measure: how much of the ink/paper contrast of the lit frames survives in the ratio of the two
    sources' isolated images. Returns the median |ln| contrasts and their quotient (smaller is better; gate 0.1)."""
    a = i1.astype(np.float64) - unlit
    b = i2.astype(np.float64) - unlit
    ok = (a > 0) & (b > 0)
    lr = np.where(ok, np.log(np.where(ok, a, 1) / np.where(ok, b, 1)), np.nan)
    l1 = np.log(np.maximum(i1.astype(np.float64), 1))
    l2 = np.log(np.maximum(i2.astype(np.float64), 1))
    c_r = abs(np.nanmedian(lr[ink & ok]) - np.nanmedian(lr[paper & ok]))
    c_1 = abs(np.median(l1[ink]) - np.median(l1[paper]))
    c_2 = abs(np.median(l2[ink]) - np.median(l2[paper]))
    return {"ratio_contrast": float(c_r), "lit_contrast": [float(c_1), float(c_2)],
            "suppression": float(c_r / max(min(c_1, c_2), 1e-9))}


@dataclass
class Shadows:
    """Per source: the dip map D = 1 - q / floor (1 in a full shadow), the shadow direction in the image (unit, away
    from the source), the starts of shadows (one pixel per edge: the dipped pixel nearest the lit side, on the low side
    next to the edge) and their dip areas in px. z is the matched line-filter score (noise units, best orientation)."""
    dip: np.ndarray  # line-filtered dip, best orientation
    direction: np.ndarray
    start: np.ndarray  # bool map
    area_px: np.ndarray  # dip area along `direction` from each start (NaN elsewhere)
    noise: float
    raw: np.ndarray | None = None  # the unfiltered dip
    raw_noise: float = float("nan")
    z: np.ndarray | None = None
    theta: np.ndarray | None = None  # index of the best line orientation
    toward: np.ndarray | None = None  # per start: True if the higher side lies toward the source (None: method A)


N_THETA = 8  # edge orientations of the line filter, 22.5 deg apart


def paper_floor(q: np.ndarray, unlit: np.ndarray | None = None, block: int = 16, reach: int = 24, n_bins: int = 12,
                local_r: int = 7, k_trim: float = 3.0) -> np.ndarray:
    """The q a pixel has when nothing shadows it: q is albedo-free only for a matte surface. Ink adds a specular term
    that the albedo does not scale and a pixel half ink, half paper falls in between, so q is a smooth function of the
    pixel's own unlit value U (q = A + B / U for a pure mix). The floor is that function, per window: the median q in
    n_bins equal-count groups of U (shadows are a few percent of a window, so a median ignores them), interpolated in U,
    then between windows. With no unlit frame it is one value per window (a low percentile). Finally the mean of the
    ratio q / floor over the pixels within k_trim noise sigmas of 1 in (2 local_r + 1)^2 windows corrects the slow
    part."""
    h, w = q.shape
    cy, cx = np.arange(block // 2, h, block), np.arange(block // 2, w, block)
    if len(cy) == 0 or len(cx) == 0:
        raise ValueError("image too small for paper_floor: no window fits")
    fy = np.clip((np.arange(h) - cy[0]) / block, 0, len(cy) - 1.001)
    fx = np.clip((np.arange(w) - cx[0]) / block, 0, len(cx) - 1.001)
    iy, ix = np.floor(fy).astype(int), np.floor(fx).astype(int)
    ty, tx = fy - iy, fx - ix
    ok = np.isfinite(q)
    curves = {}
    for i, y in enumerate(cy):
        for j, x in enumerate(cx):
            ys, xs = slice(max(0, y - reach), y + reach + 1), slice(max(0, x - reach), x + reach + 1)
            m = ok[ys, xs]
            v = q[ys, xs][m]
            if v.size < 30:
                curves[i, j] = None
            elif unlit is None:
                curves[i, j] = (np.zeros(1), np.full(1, np.percentile(v, 30.0)))
            else:
                u = unlit[ys, xs][m]
                o = np.argsort(u)
                g = np.array_split(o, min(n_bins, max(v.size // 40, 1)))
                curves[i, j] = (np.array([np.median(u[k]) for k in g]), np.array([np.median(v[k]) for k in g]))
    fall = next((c for c in curves.values() if c is not None), None)
    if fall is None:
        raise ValueError("paper_floor: no window has enough valid pixels")
    u_all = unlit if unlit is not None else np.zeros_like(q)
    P = np.zeros(q.shape)
    for i in range(len(cy) - 0):
        rows = np.nonzero(iy == i)[0]
        if not len(rows):
            continue
        for j in range(len(cx)):
            cols = np.nonzero(ix == j)[0]
            if not len(cols):
                continue
            uu = u_all[np.ix_(rows, cols)]
            acc = np.zeros(uu.shape)
            for di, dj in ((0, 0), (0, 1), (1, 0), (1, 1)):
                c = curves.get((min(i + di, len(cy) - 1), min(j + dj, len(cx) - 1))) or fall
                wgt = ((ty[rows] if di else 1 - ty[rows])[:, None] * (tx[cols] if dj else 1 - tx[cols])[None, :])
                acc += wgt * np.interp(uu, c[0], c[1])
            P[np.ix_(rows, cols)] = acc
    qq = np.where(ok, q, 0.0)
    for _ in range(2):
        r = np.where(ok, qq / P - 1.0, np.nan)
        med = np.nanmedian(r)
        hi = r[np.isfinite(r) & (r >= med)]
        # the noise, from the upper half (half-normal): a shadow lowers q, so shadows are in the lower half (#102)
        sig = 1.4826 * np.median(hi - med)
        keep = ok & (np.abs(r - med) < k_trim * sig)
        num, den = _box(np.where(keep, qq / P - 1.0, 0.0), local_r), _box(keep.astype(float), local_r)
        P = P * (1.0 + np.where(den > 0.15, num / np.maximum(den, 1e-9), 0.0))
    return P


def _line_filters(D: np.ndarray, along: int) -> np.ndarray:
    """Median of D over a line of 2 along + 1 pixels through each pixel, for N_THETA orientations (NaN-aware). A median,
    not a mean: a line is dipped only if most of it is, so a strong dip does not leak into oblique lines crossing it."""
    h, w = D.shape
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float64)
    Dz = np.nan_to_num(D, nan=0.0)
    out = np.empty((N_THETA,) + D.shape)
    for t in range(N_THETA):
        c, s_ = np.cos(np.pi * t / N_THETA), np.sin(np.pi * t / N_THETA)
        out[t] = np.median([_sample(Dz, xx + j * c, yy + j * s_) for j in range(-along, along + 1)], axis=0)
    return out

def noise_map(D: np.ndarray, U: np.ndarray | None, n_bins: int = 16) -> np.ndarray:
    """The noise sd of the dip D at each pixel. Shot noise makes it a function of the signal: the sd of D (robust, so
    edges and shadows do not count) in n_bins equal-count groups of the unlit value U, interpolated. No U: one value."""
    ok = np.isfinite(D)
    if U is None:
        return np.full(D.shape, _robust_sd(D))
    u, v = U[ok], D[ok]
    o = np.argsort(u)
    g = np.array_split(o, n_bins)
    cu = np.array([np.median(u[k]) for k in g])
    cs = np.array([_robust_sd(v[k]) for k in g])
    return np.interp(np.where(ok, U, cu[0]), cu, cs)


def shadows(q: np.ndarray, source_cam: np.ndarray, along: int = 3, k_sig: float = 7.0, reach_px: int = 10,
            lit_k: float = 5.0) -> Shadows:
    """Shadow dips of one source. source_cam: its position in the camera frame (x right, y down, z forward), metres;
    a source in the lens plane has its epipole at infinity along (x, y), and shadows point the other way. k_sig is the
    start threshold in line-filter sigmas: 7 since the torch-only rig (5 up to the two-source held-out runs; at 5,
    false starts on printed ink lay just above it)."""
    d = -np.asarray(source_cam[:2], float)
    d = d / np.linalg.norm(d)
    ok = np.isfinite(q)
    U = getattr(q, "unlit", None)
    P = paper_floor(q, U)
    # A shadow is measurable only where the source lights the surface: the unshadowed q (the floor) must stand well
    # above q's pixel noise. Without this a source that adds nothing turns noise / ~0 into dips everywhere.
    qz = np.where(ok, q, 0.0)
    sq = _robust_sd(np.where(ok, qz - _box(qz, 1), np.nan)) * 1.06  # the 3 x 3 mean takes 1/9 of the variance
    ok = ok & (P > lit_k * sq)
    D = np.where(ok, 1.0 - qz / np.maximum(P, 1e-9), np.nan)
    if ok.sum() < 100:  # the source lights (almost) nothing: no shadow can be measured
        nan = np.full(q.shape, np.nan)
        return Shadows(nan, d, np.zeros(q.shape, bool), nan.copy(), float("nan"), D, float("nan"))
    sd_px = noise_map(D, U)
    F = _line_filters(D / sd_px, along)  # (N_THETA, h, w), in pixel-noise sigmas
    sig = np.array([_robust_sd(F[t]) for t in range(N_THETA)])  # noise of the median of 2 along + 1 pixels
    med = np.array([np.nanmedian(F[t]) for t in range(N_THETA)])
    Zs = np.where(ok[None], (F - med[:, None, None]) / sig[:, None, None], -np.inf)
    zbest, tbest = Zs.max(0), Zs.argmax(0)
    start = _thin(zbest, tbest, d, k_sig)
    Fb = np.nan_to_num((np.take_along_axis(F, tbest[None], 0)[0] - med[tbest]) * sd_px, nan=0.0)  # dip fraction
    area = np.full(D.shape, np.nan)
    ys, xs = np.nonzero(start)
    if len(ys):
        acc = np.zeros(len(ys))
        run = np.ones(len(ys), bool)
        for j in range(0, reach_px + 1):  # the contiguous dip along the shadow direction
            xj, yj = xs + j * d[0], ys + j * d[1]
            # still at least one pixel-noise sigma above the floor
            run &= _sample(np.where(np.isfinite(zbest), zbest, -1e3), xj, yj) > 1.0
            acc += np.where(run, _sample(Fb, xj, yj), 0.0)
        area[ys, xs] = acc
    return Shadows(Fb, d, start, area, float(np.mean(sig)), D, _robust_sd(D), zbest, tbest)


def _thin(z: np.ndarray, th: np.ndarray, d: np.ndarray, k: float) -> np.ndarray:
    """One start per edge line: a pixel whose line score is significant and not lower than its two neighbours across
    the line (the lit one must be strictly lower, so a plateau starts at its lit side)."""
    out = np.zeros(z.shape, bool)
    ys, xs = np.nonzero(z > k)
    if not len(ys):
        return out
    ang = np.pi * th[ys, xs] / N_THETA
    nrm = np.stack([-np.sin(ang), np.cos(ang)], 1)  # across the line (x, y)
    nrm = np.where((nrm @ d)[:, None] < 0, -nrm, nrm)  # pointing away from the source
    zz = np.where(np.isfinite(z), z, -1e9)
    lit = _sample(zz, xs - nrm[:, 0], ys - nrm[:, 1])  # nearer the source
    dark = _sample(zz, xs + nrm[:, 0], ys + nrm[:, 1])
    zc = zz[ys, xs]
    out[ys, xs] = (zc > lit) & (zc >= dark)
    return out


def depth_edges(sh: dict[str, Shadows]) -> dict:
    """Depth edges: the shadow starts of every source. Each start sits on the low side next to the edge; the side toward
    the sources is the higher one."""
    edge = np.zeros(next(iter(sh.values())).start.shape, bool)
    for s in sh.values():
        edge |= s.start
    return {"edge": edge}


def sign_from_depth(sh: dict[str, Shadows], height: np.ndarray, cx: np.ndarray, cy: np.ndarray,
                    valid: np.ndarray, r0: float = 4.0, r1: float = 36.0, half: float = 32.0, k: float = 3.0,
                    min_n: int = 3) -> dict:
    """G-TOPO-TWIN-4 method B: each start's sign from a depth map, not from the shadow's side (under an overhang the
    shadow lies on the source side of the edge and method A's rule inverts). height: a grid of depth cells (higher is
    larger, metres) with pixel centres cx (columns) and cy (rows) and a validity mask. For each start, the cells within
    `half` px across the source direction and r0..r1 px along it, on the source side and on the far side; the side
    whose median is higher by at least k standard errors (robust spread of each band, at least min_n cells each) is
    the higher side. Undecided starts keep method A's sign (higher toward the source). Sets each Shadows.toward and
    returns counts."""
    gx, gy = np.meshgrid(np.asarray(cx, float), np.asarray(cy, float))
    ok = np.asarray(valid, bool) & np.isfinite(height)
    px, py, hv = gx[ok], gy[ok], np.asarray(height, float)[ok]
    n_start = n_dec = n_flip = 0
    for s in sh.values():
        tw = np.ones(s.start.shape, bool)
        d = np.asarray(s.direction, float)
        for y, x in zip(*np.nonzero(s.start)):
            rx, ry = px - x, py - y
            t = rx * d[0] + ry * d[1]  # along the shadow direction (away from the source)
            across = np.abs(ry * d[0] - rx * d[1]) <= half
            a = hv[across & (t <= -r0) & (t >= -r1)]  # source side
            b = hv[across & (t >= r0) & (t <= r1)]
            n_start += 1
            if len(a) < min_n or len(b) < min_n:
                continue
            sa = max(_robust_sd(a), 1e-12)
            sb = max(_robust_sd(b), 1e-12)
            diff = float(np.median(a) - np.median(b))
            se = 1.2533 * np.sqrt(sa * sa / len(a) + sb * sb / len(b))
            if abs(diff) >= k * se:
                n_dec += 1
                tw[y, x] = diff > 0
                n_flip += int(diff <= 0)
        s.toward = tw
    return {"starts": n_start, "decided": n_dec, "flipped_from_method_a": n_flip}


def step_from_shadow(area_px: float, b_m: float, z_m: float, f_px: float) -> float:
    """dz = area * z^2 / (f_px * |b|): the step whose shadow has that area along the source direction."""
    return area_px * z_m ** 2 / (f_px * b_m)


def shadow_tolerance(z_m: float, f_px: float, b_m: float, dz_m: float, delta_w_px: float = 0.05) -> float:
    """T_s = 3 * delta_w * z^2 / (f_px * b) + 0.1 * dz (b calibration)."""
    return 3 * delta_w_px * z_m ** 2 / (f_px * b_m) + 0.1 * dz_m
