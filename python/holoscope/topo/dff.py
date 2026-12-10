"""Depth from focus: the core's `DepthFromFocus` through the C ABI, and a numpy reference of the same algorithm.

The reference mirrors core/src/topo_dff.cpp step by step (modified Laplacian of the captured slice, integer resampling,
clamped box sums, streaming peak window, thresholded centroid) so the two can be compared on the same stack: the integer outputs
(all-in-focus image, slice index, flags) agree exactly and the depths to rounding.
"""
from __future__ import annotations

import ctypes as C
from dataclasses import dataclass, field
from typing import Iterable, Sequence

import numpy as np

VALID, EDGE_PEAK, LOW_CONTRAST, BAD_FIT = 1, 2, 4, 8


@dataclass(frozen=True)
class DffParams:
    stride: int = 4
    window_r: int = 6
    aif_r: int = 2
    fit_half: int = 4
    threshold: float = 1.0 / 3
    rel_noise: float = 0.03
    min_ratio: float = 1.10
    min_z: float = 6.0


@dataclass
class DffResult:
    depth_d: np.ndarray  # (gh, gw) float32, diopters, NaN where not valid
    sigma_d: np.ndarray  # (gh, gw) float32, diopters
    peak: np.ndarray  # (gh, gw) float32
    flags: np.ndarray  # (gh, gw) uint8
    aif: np.ndarray  # (h, w) uint8
    index: np.ndarray  # (h, w) uint8
    noise_floor: float
    stride: int
    focus_d: np.ndarray = field(default_factory=lambda: np.zeros(0))

    @property
    def valid(self) -> np.ndarray:
        return (self.flags & VALID) != 0


def cell_centres(n_cells: int, stride: int, size: int) -> np.ndarray:
    c = np.arange(n_cells) * stride + stride // 2
    return np.minimum(c, size - 1)


def breathing_scale(focus_d: Sequence[float], focal_length_m: float, ref: int | None = None) -> np.ndarray:
    """Thin-lens magnification of each slice relative to slice `ref` (default: the middle one) for a fixed object.

    A lens focused at D diopters sits v = 1 / (1/f - D) from the sensor; a fixed object's image scales with v. The
    returned values map reference to slice coordinates (DffSliceXform.scale)."""
    d = np.asarray(focus_d, dtype=float)
    if not np.all(np.isfinite(d)):
        raise ValueError("focus distances must be finite")
    if not focal_length_m > 0:
        raise ValueError("focal length must be positive")
    denom = 1.0 / focal_length_m - d
    if (denom <= 0).any():
        raise ValueError("focus distance at or beyond the focal length: the object distance is not finite")
    v = 1.0 / denom
    r = len(d) // 2 if ref is None else ref
    return v / v[r]


def window_half(focus_d: Sequence[float], dof_d: float, span_dof: float = 0.8) -> int:
    """Centroid window half-width in slices so the window spans +-span_dof depths of field (1..8)."""
    d = np.abs(np.diff(np.asarray(focus_d, dtype=float)))
    if d.size == 0:
        return 1
    return int(min(8, max(1, np.ceil(span_dof * dof_d / float(np.median(d))))))


# ---------------------------------------------------------------------------------------------------------- native


def _lib() -> C.CDLL:
    from .. import native

    L = native.lib()
    if not getattr(L, "_hsp_dff_sigs", False):
        vp, i, d, ip = C.c_void_p, C.c_int, C.c_double, C.POINTER(C.c_int)
        sigs = {
            "hsp_dff_create": (vp, [i, i, i, i, i, i, d, d, d, d]),
            "hsp_dff_add_slice": (i, [vp, vp, i, d, d, d, d]),
            "hsp_dff_grid_size": (i, [vp, ip, ip]),
            "hsp_dff_image_size": (i, [vp, ip, ip]),
            "hsp_dff_finish": (i, [vp, vp, vp, vp, vp, vp, vp, C.POINTER(C.c_double)]),
            "hsp_dff_free": (None, [vp]),
        }
        for name, (res, args) in sigs.items():
            fn = getattr(L, name)
            fn.restype, fn.argtypes = res, args
        L._hsp_dff_sigs = True
    return L


def run_native(slices: Iterable[np.ndarray], focus_d: Sequence[float], scale: Sequence[float] | None = None,
               shift: Sequence[tuple[float, float]] | None = None, params: DffParams = DffParams()) -> DffResult:
    """Runs the core on 8-bit luma slices given in focus order. scale/shift: reference -> slice similarity."""
    L = _lib()
    fd = [float(x) for x in focus_d]
    h = None
    try:
        for k, img in enumerate(slices):
            a = np.ascontiguousarray(img, dtype=np.uint8)
            if h is None:
                H, W = a.shape
                h = L.hsp_dff_create(W, H, params.stride, params.window_r, params.aif_r, params.fit_half,
                                     params.threshold, params.rel_noise, params.min_ratio, params.min_z)
                if not h:
                    raise ValueError("hsp_dff_create failed")
            if a.shape != (H, W):
                raise ValueError("slices differ in size")
            s = 1.0 if scale is None else float(scale[k])
            tx, ty = (0.0, 0.0) if shift is None else (float(shift[k][0]), float(shift[k][1]))
            if L.hsp_dff_add_slice(h, a.ctypes.data, W, fd[k], s, tx, ty) != 0:
                raise ValueError(f"slice {k} refused (focus order must be monotonic)")
        if h is None:
            raise ValueError("no slices")
        gw, gh = C.c_int(), C.c_int()
        L.hsp_dff_grid_size(h, C.byref(gw), C.byref(gh))
        shp = (gh.value, gw.value)
        depth = np.empty(shp, np.float32)
        sigma = np.empty(shp, np.float32)
        peak = np.empty(shp, np.float32)
        flags = np.empty(shp, np.uint8)
        aif = np.empty((H, W), np.uint8)
        index = np.empty((H, W), np.uint8)
        nf = C.c_double()
        if L.hsp_dff_finish(h, depth.ctypes.data, sigma.ctypes.data, peak.ctypes.data, flags.ctypes.data,
                            aif.ctypes.data, index.ctypes.data, C.byref(nf)) != 0:
            raise ValueError("hsp_dff_finish failed")
    finally:
        if h:
            L.hsp_dff_free(h)
    return DffResult(depth, sigma, peak, flags, aif, index, nf.value, params.stride, np.asarray(fd))


# ------------------------------------------------------------------------------------------------------- reference


def _round256(frac: np.ndarray) -> np.ndarray:
    return np.floor(frac * 256.0 + 0.5).astype(np.int64)  # lround for non-negative values


def warp(src: np.ndarray, scale: float, tx: float = 0.0, ty: float = 0.0) -> np.ndarray:
    """Integer bilinear resampling exactly as the core's warp_slice (reference -> slice similarity)."""
    h, w = src.shape
    if scale == 1.0 and tx == 0.0 and ty == 0.0:
        return src.copy()
    cx, cy = 0.5 * (w - 1), 0.5 * (h - 1)

    def axis(n: int, c: float, t: float) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        s = c + scale * (np.arange(n) - c) + t
        f = np.floor(s)
        i = f.astype(np.int64)
        a = _round256(s - f)
        carry = a == 256
        i[carry] += 1
        a[carry] = 0
        return np.clip(i, 0, n - 1), np.clip(i + 1, 0, n - 1), a

    x0, x1, ax = axis(w, cx, tx)
    y0, y1, ay = axis(h, cy, ty)
    s = src.astype(np.int64)
    top = s[y0][:, x0] * (256 - ax) + s[y0][:, x1] * ax
    bot = s[y1][:, x0] * (256 - ax) + s[y1][:, x1] * ax
    out = (top * (256 - ay)[:, None] + bot * ay[:, None] + 32768) >> 16
    return out.astype(src.dtype)


def warp_nearest(src: np.ndarray, scale: float, tx: float = 0.0, ty: float = 0.0) -> np.ndarray:
    """Nearest-neighbour resampling exactly as the core's warp_nearest (the all-in-focus luma)."""
    h, w = src.shape
    cx, cy = 0.5 * (w - 1), 0.5 * (h - 1)
    ix = np.clip(np.floor(cx + scale * (np.arange(w) - cx) + tx + 0.5).astype(np.int64), 0, w - 1)
    iy = np.clip(np.floor(cy + scale * (np.arange(h) - cy) + ty + 0.5).astype(np.int64), 0, h - 1)
    return src[iy][:, ix]


def modified_laplacian(img: np.ndarray) -> np.ndarray:
    p = np.pad(img.astype(np.int32), 1, mode="edge")
    c = p[1:-1, 1:-1]
    return np.abs(2 * c - p[1:-1, :-2] - p[1:-1, 2:]) + np.abs(2 * c - p[:-2, 1:-1] - p[2:, 1:-1])


def _box(a: np.ndarray, r: int) -> np.ndarray:
    """Clamped box sum of radius r (edge replication), int64."""
    if r == 0:
        return a.astype(np.int64)
    p = np.pad(a.astype(np.int64), r, mode="edge")
    cs = np.cumsum(np.pad(p, ((0, 0), (1, 0))), axis=1)
    hsum = cs[:, 2 * r + 1:] - cs[:, :-2 * r - 1]
    cs = np.cumsum(np.pad(hsum, ((1, 0), (0, 0))), axis=0)
    return cs[2 * r + 1:] - cs[:-2 * r - 1]


def run_reference(slices: Iterable[np.ndarray], focus_d: Sequence[float], scale: Sequence[float] | None = None,
                  shift: Sequence[tuple[float, float]] | None = None, params: DffParams = DffParams()) -> DffResult:
    p = params
    Hh, K = p.fit_half, 2 * p.fit_half + 1
    fd: list[float] = []
    state = None
    for k, img in enumerate(slices):
        a = np.asarray(img, dtype=np.uint8)
        if state is None:
            h, w = a.shape
            gh, gw = -(-h // p.stride), -(-w // p.stride)
            cy, cx = cell_centres(gh, p.stride, h), cell_centres(gw, p.stride, w)
            state = dict(best=np.full((gh, gw), -1), win=np.full((gh, gw, K), np.nan, np.float32),
                         ring=np.full((gh, gw, Hh), np.nan, np.float32), mins=np.full((gh, gw), np.inf, np.float32),
                         aif_best=np.full((h, w), -1, np.int64), aif=np.zeros((h, w), np.uint8),
                         idx=np.zeros((h, w), np.uint8))
        f = float(focus_d[k])
        if len(fd) >= 2 and (fd[-1] - fd[-2]) * (f - fd[-1]) <= 0:
            raise ValueError("focus order must be monotonic")
        fd.append(f)
        s = 1.0 if scale is None else float(scale[k])
        tx, ty = (0.0, 0.0) if shift is None else (float(shift[k][0]), float(shift[k][1]))
        warped = warp_nearest(a, s, tx, ty)
        ml = warp(modified_laplacian(a), s, tx, ty)
        sml = _box(ml, p.aif_r)
        better = sml > state["aif_best"]
        state["aif_best"][better] = sml[better]
        state["aif"][better] = warped[better]
        state["idx"][better] = k
        v = _box(ml, p.window_r)[np.ix_(cy, cx)].astype(np.float32)
        best, win, ring = state["best"], state["win"], state["ring"]
        new = (best < 0) | (v > win[..., Hh])
        win[new, :Hh] = ring[new]
        win[new, Hh] = v[new]
        win[new, Hh + 1:] = np.nan
        best[new] = k
        off = k - best
        for j in range(1, Hh + 1):
            m = ~new & (off == j)
            win[m, Hh + j] = v[m]
        ring[..., :-1] = ring[..., 1:]
        ring[..., -1] = v
        state["mins"] = np.minimum(state["mins"], v)
    if state is None:
        raise ValueError("no slices")
    return _finish_reference(state, np.asarray(fd), p)


def _finish_reference(state: dict, fd: np.ndarray, p: DffParams) -> DffResult:
    Hh, K = p.fit_half, 2 * p.fit_half + 1
    best, win, mins = state["best"], state["win"], state["mins"]
    gh, gw = best.shape
    n = len(fd)
    depth = np.full((gh, gw), np.nan, np.float32)
    sigma = np.full((gh, gw), np.nan, np.float32)
    flags = np.zeros((gh, gw), np.uint8)
    flat = mins.ravel().copy()
    k = flat.size // 20
    floor = max(1.0, float(np.partition(flat, k)[k])) / (2.0 * p.window_r + 1.0)
    res = DffResult(depth, sigma, win[..., Hh].copy(), flags, state["aif"], state["idx"], floor, p.stride, fd)
    if n < 3:
        return res
    rel = p.rel_noise
    flags[(best <= 0) | (best >= n - 1)] |= EDGE_PEAK
    lo = np.maximum(1.0, mins.astype(np.float64))
    hi = np.maximum(1.0, win[..., Hh].astype(np.float64))
    s_lo = np.sqrt(rel * rel + (floor / lo) ** 2)
    flags[(hi < p.min_ratio * lo) | (np.log(hi / lo) < p.min_z * s_lo)] |= LOW_CONTRAST
    todo = flags == 0
    idx = best[..., None] - Hh + np.arange(K)
    ok = (idx >= 0) & (idx < n) & ~np.isnan(win)
    x = np.where(ok, fd[np.clip(idx, 0, n - 1)] - fd[np.clip(best, 0, n - 1)][..., None], 0.0)
    v = np.where(ok, win, 0.0).astype(np.float64)
    s = np.sqrt(rel * rel * v * v + floor * floor)
    thr = lo + p.threshold * (hi - lo)
    m = ok.sum(-1)
    first = np.argmax(ok, axis=-1)
    last = K - 1 - np.argmax(ok[..., ::-1], axis=-1)
    v_first = np.take_along_axis(v, first[..., None], -1)[..., 0]
    v_last = np.take_along_axis(v, last[..., None], -1)[..., 0]
    i_first = np.take_along_axis(idx, first[..., None], -1)[..., 0]
    i_last = np.take_along_axis(idx, last[..., None], -1)[..., 0]
    few = todo & (m < 3)
    cut = todo & ~few & ((v_first > thr) | (v_last > thr))
    at_end = ((v_first > thr) & (i_first == 0)) | ((v_last > thr) & (i_last == n - 1))
    flags[few] = BAD_FIT
    flags[cut & at_end] = EDGE_PEAK
    flags[cut & ~at_end] = BAD_FIT
    wt = np.where(ok & (v > thr[..., None]), v - thr[..., None], 0.0)
    W = wt.sum(-1)
    with np.errstate(divide="ignore", invalid="ignore"):
        cen = (wt * x).sum(-1) / W
        g = (x - cen[..., None]) / W[..., None]
        var = np.where(wt > 0, g * g * s * s, 0.0).sum(-1)
    fitted = todo & ~few & ~cut & (W > 0)
    flags[todo & ~few & ~cut & ~(W > 0)] = BAD_FIT
    flags[fitted] = VALID
    depth[fitted] = (fd[best[fitted]] + cen[fitted]).astype(np.float32)
    sigma[fitted] = np.sqrt(var[fitted]).astype(np.float32)
    return res
