"""Gyro motion blur: the twin of ShakeModel.java plus the host-side measurements of G-SHAKE (docs/gates/CAPTURE.md).

- ``path``: image path (px) of the gyro rotation over an exposure window, as ShakeModel.path.
- ``estimate_offset``: the gyro-to-frame clock offset from image data alone (per-row-band sharpness loss against
  per-row-band predicted blur, Pearson correlation maximised over the offset).
- ``kernel``: the blur kernel of a window (path rasterised with bilinear splats, unit sum).
- ``wiener``: non-blind deconvolution of an image with its kernel (fixed regularisation).

Gyro samples come from the app's gyro_<run>.csv (t_ns, wx, wy, wz; rad/s; gyro clock).
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np


@dataclass
class Gyro:
    t: np.ndarray   # ns, int64, ascending
    w: np.ndarray   # (n, 3) rad/s

    @staticmethod
    def read_csv(path: str | Path) -> "Gyro":
        a = np.loadtxt(path, delimiter=",", skiprows=1, dtype=np.float64, ndmin=2)  # one sample is still a row
        t = np.loadtxt(path, delimiter=",", skiprows=1, usecols=0, dtype=np.int64, ndmin=1)
        order = np.argsort(t, kind="stable")
        return Gyro(t[order], a[order, 1:4])


@dataclass
class Blur:
    rms_px: float
    extent_px: float
    du: float
    dv: float
    u: np.ndarray
    v: np.ndarray
    tt: np.ndarray


def path(g: Gyro, t0: int, t1: int, f_px: float, sensor_orientation: int = 90, max_gap_ns: int = 15_000_000
         ) -> Blur | None:
    """ShakeModel.path: trapezoid-integrated rotation over [t0, t1] (samples linear in between), mapped to the
    sensor: +f theta_x along columns, -f theta_y along rows for a sensor at 90 degrees, rotated by
    (orientation - 90)."""
    t = g.t
    if len(t) < 2 or t1 <= t0 or t[0] > t0 or t[-1] < t1:
        return None
    # first sample after t0 (a sample at t0 itself is the window's start; t[0] <= t0 here, so i >= 1)
    i = max(1, int(np.searchsorted(t, t0, side="left")))
    e = int(np.searchsorted(t, t1, side="left"))
    if i >= len(t):
        return None
    inside = np.arange(i, len(t))
    inside = inside[t[inside] < t1]
    tt = np.concatenate([[t0], t[inside], [t1]]).astype(np.int64)
    wx = np.interp(tt.astype(np.float64), t.astype(np.float64), g.w[:, 0])
    wy = np.interp(tt.astype(np.float64), t.astype(np.float64), g.w[:, 1])
    gap_end = 0 < e < len(t) and t[e] - t[e - 1] > max_gap_ns
    if np.any(np.diff(tt) > max_gap_ns) or t[i] - t[i - 1] > max_gap_ns or gap_end:
        return None
    dt = np.diff(tt) * 1e-9
    thx = np.concatenate([[0.0], np.cumsum(0.5 * (wx[1:] + wx[:-1]) * dt)])
    thy = np.concatenate([[0.0], np.cumsum(0.5 * (wy[1:] + wy[:-1]) * dt)])
    a = math.radians(sensor_orientation - 90)
    du0, dv0 = f_px * thx, -f_px * thy
    u = math.cos(a) * du0 - math.sin(a) * dv0
    v = math.sin(a) * du0 + math.cos(a) * dv0
    w = np.diff(tt).astype(np.float64)
    tw = w.sum()
    mu = (w * 0.5 * (u[1:] + u[:-1])).sum() / tw
    mv = (w * 0.5 * (v[1:] + v[:-1])).sum() / tw
    au, av, bu, bv = u[:-1] - mu, v[:-1] - mv, u[1:] - mu, v[1:] - mv
    r2 = (w * (au * au + av * av + au * bu + av * bv + bu * bu + bv * bv) / 3.0).sum() / tw
    ext = float(np.max(np.hypot(u[1:] - u[0], v[1:] - v[0])))
    return Blur(math.sqrt(r2), ext, float(u[-1] - u[0]), float(v[-1] - v[0]), u, v, tt)


def rms_along(b: Blur, normal: tuple[float, float]) -> float:
    """RMS extent of the path projected on a unit direction (u, v), time-weighted, exact for straight segments."""
    nu, nv = normal
    p = b.u * nu + b.v * nv
    w = np.diff(b.tt).astype(np.float64)
    m = (w * 0.5 * (p[1:] + p[:-1])).sum() / w.sum()
    a, c = p[:-1] - m, p[1:] - m
    return float(math.sqrt((w * (a * a + a * c + c * c) / 3.0).sum() / w.sum()))


def width_along(b: Blur, normal: tuple[float, float], samples: int = 4001) -> float:
    """10-90 % width of the path's position along a unit direction, uniform in time: the 10-90 % rise of the edge
    spread function this motion alone would give an ideal edge with that normal."""
    tt = b.tt.astype(np.float64)
    ts = np.linspace(tt[0], tt[-1], samples)
    p = np.interp(ts, tt, b.u * normal[0] + b.v * normal[1])
    q10, q90 = np.quantile(p, [0.1, 0.9])
    return float(q90 - q10)


def kernel(b: Blur, size: int | None = None, step_px: float = 0.05) -> np.ndarray:
    """The path rasterised (uniform in time, bilinear splats), unit sum, centred on the path's mean."""
    tt = b.tt.astype(np.float64)
    ts = np.arange(tt[0], tt[-1], max(1.0, (tt[-1] - tt[0]) / max(16, int(b.extent_px / step_px) + 1)))
    u = np.interp(ts, tt, b.u)
    v = np.interp(ts, tt, b.v)
    u, v = u - u.mean(), v - v.mean()
    r = int(math.ceil(max(np.abs(u).max(), np.abs(v).max()))) + 2
    n = size or (2 * r + 1)
    c = n // 2
    k = np.zeros((n, n))
    x, y = u + c, v + c
    x0, y0 = np.floor(x).astype(int), np.floor(y).astype(int)
    fx, fy = x - x0, y - y0
    for dx, dy, wgt in ((0, 0, (1 - fx) * (1 - fy)), (1, 0, fx * (1 - fy)), (0, 1, (1 - fx) * fy), (1, 1, fx * fy)):
        xi, yi = x0 + dx, y0 + dy
        ok = (xi >= 0) & (xi < n) & (yi >= 0) & (yi < n)
        np.add.at(k, (yi[ok], xi[ok]), wgt[ok])
    return k / k.sum()


def wiener(img: np.ndarray, k: np.ndarray, nsr: float = 0.01) -> np.ndarray:
    """Wiener deconvolution with a constant noise-to-signal ratio (fixed, chosen before the run), edge-padded."""
    a = np.asarray(img, dtype=np.float64)
    pad = k.shape[0]
    p = np.pad(a, pad, mode="edge")
    K = np.zeros_like(p)
    kh, kw = k.shape
    K[:kh, :kw] = k
    K = np.roll(K, (-(kh // 2), -(kw // 2)), axis=(0, 1))
    F, H = np.fft.rfft2(p), np.fft.rfft2(K)
    out = np.fft.irfft2(F * np.conj(H) / (np.abs(H) ** 2 + nsr), s=p.shape)
    return out[pad:-pad, pad:-pad]


# ----------------------------------------------------------------------------- clock offset (G-SHAKE-1)

def band_sharpness(img: np.ndarray, bands: int) -> np.ndarray:
    """Mean squared gradient per horizontal band."""
    a = np.asarray(img, dtype=np.float64)
    gx = np.zeros_like(a)
    gy = np.zeros_like(a)
    gx[:, 1:-1] = 0.5 * (a[:, 2:] - a[:, :-2])
    gy[1:-1] = 0.5 * (a[2:] - a[:-2])
    e = gx * gx + gy * gy
    h = a.shape[0]
    return np.array([e[b * h // bands:(b + 1) * h // bands].mean() for b in range(bands)])


@dataclass
class FrameTiming:
    t_ns: int           # sensor timestamp (start of exposure of the sensor's row 0)
    exposure_ns: int
    skew_ns: int        # rolling shutter skew of the full sensor
    rows_full: int      # sensor rows
    row0: int           # first sensor row of the image (crop offset)
    rows: int           # image rows (in sensor rows)


def band_windows(ft: FrameTiming, bands: int, offset_ns: float) -> list[tuple[int, int]]:
    out = []
    for b in range(bands):
        r = ft.row0 + (b + 0.5) * ft.rows / bands
        t0 = ft.t_ns + r / max(1, ft.rows_full - 1) * ft.skew_ns + offset_ns
        out.append((int(round(t0)), int(round(t0 + ft.exposure_ns))))
    return out


def estimate_offset(images: list[np.ndarray], timing: list[FrameTiming], g: Gyro, f_px: float,
                    sensor_orientation: int = 90, bands: int = 8, search_ms: float = 30.0, step_ms: float = 0.25
                    ) -> dict[str, Any]:
    """The offset (ns, added to camera time to get gyro time) maximising Pearson r between per-band predicted blur
    and per-band sharpness loss 1 - S / max_frames(S)."""
    S = np.array([band_sharpness(im, bands) for im in images])
    top = S.max(axis=0, keepdims=True)
    loss = np.where(top > 0, 1.0 - S / np.where(top > 0, top, 1.0), np.nan)  # a band with no sharpness: no loss
    offs = np.arange(-search_ms, search_ms + 1e-9, step_ms) * 1e6
    rs = []
    for o in offs:
        pred, meas = [], []
        for k, ft in enumerate(timing):
            for b, (t0, t1) in enumerate(band_windows(ft, bands, o)):
                bl = path(g, t0, t1, f_px, sensor_orientation)
                if bl is None or not np.isfinite(loss[k, b]):
                    continue
                pred.append(bl.rms_px)
                meas.append(loss[k, b])
        if len(pred) < 10 or np.std(pred) == 0 or np.std(meas) == 0:
            rs.append(np.nan)
        else:
            rs.append(float(np.corrcoef(pred, meas)[0, 1]))
    rs_a = np.array(rs)
    if np.all(np.isnan(rs_a)):
        return {"error": "the gyro does not cover the frames at any offset"}
    k = int(np.nanargmax(rs_a))
    return {"offset_ns": float(offs[k]), "r": float(rs_a[k]), "offsets_ms": (offs / 1e6).tolist(),
            "r_curve": [None if math.isnan(x) else x for x in rs], "bands": bands, "frames": len(images)}
