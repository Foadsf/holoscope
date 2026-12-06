"""Slanted-edge spatial frequency response (ISO 12233 e-SFR), numpy only.

Method: the edge is located per row (centroid of the windowed row derivative), a straight line is fitted, every
pixel of the region is projected onto the edge normal and binned at 1/oversample pixel into the edge spread function
(ESF); its central difference is the line spread function (LSF), Hamming-windowed about its centroid; the SFR is the
magnitude of its DFT normalised at zero frequency and divided by the central difference's own response.
Frequencies are in cycles per pixel of the image's own grid. A near-horizontal edge is handled by transposing.

    esfr(img, roi=(y0, y1, x0, x1)) -> {"freq_cy_px", "mtf", "mtf50", "f10", "angle_deg", ...}
"""
from __future__ import annotations

import math
from typing import Any

import numpy as np


def _crossing(freq: np.ndarray, mtf: np.ndarray, level: float) -> float:
    """First frequency where mtf falls to level (linear interpolation); NaN if it never does."""
    below = np.nonzero(mtf < level)[0]
    if below.size == 0:
        return math.nan
    k = int(below[0])
    if k == 0:
        return 0.0
    f0, f1, m0, m1 = freq[k - 1], freq[k], mtf[k - 1], mtf[k]
    return float(f0 + (m0 - level) * (f1 - f0) / (m0 - m1)) if m0 != m1 else float(f0)


def _hamming(n: int, centre: float, half: float) -> np.ndarray:
    x = np.arange(n) - centre
    w = 0.54 + 0.46 * np.cos(np.pi * np.clip(x / half, -1, 1))
    w[np.abs(x) > half] = 0.08
    return w


def edge_locations(a: np.ndarray) -> np.ndarray:
    """Per row: centroid (x, pixels) of the windowed |derivative| of the row."""
    rows, cols = a.shape
    d = np.zeros_like(a)
    d[:, 1:-1] = 0.5 * (a[:, 2:] - a[:, :-2])
    d = np.abs(d)
    x = np.arange(cols, dtype=np.float64)
    loc = np.empty(rows)
    for r in range(rows):
        row = d[r]
        c0 = float((row * x).sum() / row.sum()) if row.sum() > 0 else cols / 2
        w = _hamming(cols, c0, cols / 2)
        rw = row * w
        loc[r] = float((rw * x).sum() / rw.sum()) if rw.sum() > 0 else c0
    return loc


def esfr(img: np.ndarray, roi: tuple[int, int, int, int] | None = None, oversample: int = 4,
         line: tuple[float, float, bool] | None = None) -> dict[str, Any]:
    """line: (slope, intercept, transposed) of another esfr() result ("line" key) on the same region, used instead of
    fitting this image's own edge: images of one scene that differ in noise are then projected identically."""
    a = np.asarray(img, dtype=np.float64)
    if a.ndim != 2:
        raise ValueError("esfr needs a single-channel image")
    if roi is not None:
        y0, y1, x0, x1 = roi
        a = a[y0:y1, x0:x1]
    gx = np.abs(np.diff(a, axis=1)).mean()
    gy = np.abs(np.diff(a, axis=0)).mean()
    transposed = bool(gy > gx) if line is None else bool(line[2])
    if transposed:
        a = a.T
    rows, cols = a.shape
    if rows < 8 or cols < 8:
        raise ValueError("region too small")
    y = np.arange(rows, dtype=np.float64)
    if line is None:
        loc = edge_locations(a)
        slope, intercept = np.polyfit(y, loc, 1)
        # refit once with the rows' locations relative to the line (drops gross outliers, e.g. a dust speck)
        resid = loc - (slope * y + intercept)
        keep = np.abs(resid - np.median(resid)) <= max(1.0, 4 * np.median(np.abs(resid - np.median(resid))))
        if keep.sum() >= max(4, rows // 2):
            slope, intercept = np.polyfit(y[keep], loc[keep], 1)
    else:
        slope, intercept = float(line[0]), float(line[1])
    angle = math.degrees(math.atan(slope))
    # project every pixel on the edge normal (distance along x from the edge line, scaled by cos)
    xx = np.arange(cols, dtype=np.float64)[None, :]
    dist = (xx - (slope * y[:, None] + intercept)) * math.cos(math.atan(slope))
    nb = int(math.floor(cols * oversample))
    lo = -nb / (2.0 * oversample)
    idx = np.floor((dist - lo) * oversample).astype(np.int64)
    ok = (idx >= 0) & (idx < nb)
    sums = np.bincount(idx[ok], weights=a[ok], minlength=nb)
    counts = np.bincount(idx[ok], minlength=nb).astype(np.float64)
    filled = counts > 0
    if filled.sum() < nb // 2:
        raise ValueError("edge too steep or too short for the oversampled ESF")
    esf = np.interp(np.arange(nb), np.nonzero(filled)[0], sums[filled] / counts[filled])
    # trim to the bins well covered on both sides (the ends of a slanted region are covered by few rows)
    lsf = np.zeros(nb)
    lsf[1:-1] = 0.5 * (esf[2:] - esf[:-2])
    if abs(lsf.min()) > abs(lsf.max()):
        lsf = -lsf
    c = float((np.abs(lsf) * np.arange(nb)).sum() / np.abs(lsf).sum())
    lsf = lsf * _hamming(nb, c, nb / 2)
    spec = np.abs(np.fft.rfft(lsf))
    if not spec[0] > 0:  # also refuses a NaN spectrum (a NaN pixel in the region)
        raise ValueError("no edge contrast")
    mtf = spec / spec[0]
    freq = np.arange(mtf.size) * oversample / nb          # cycles per pixel
    corr = np.sinc(2 * freq / oversample)                 # response of the central difference over 1/oversample px
    mtf = mtf / np.where(np.abs(corr) > 0.1, corr, 0.1)
    keep_f = freq <= 1.0
    freq, mtf = freq[keep_f], mtf[keep_f]
    contrast = float(esf[-max(1, nb // 8):].mean() - esf[: max(1, nb // 8)].mean())
    return {"freq_cy_px": freq, "mtf": mtf, "mtf50": _crossing(freq, mtf, 0.5), "f10": _crossing(freq, mtf, 0.1),
            "angle_deg": angle, "transposed": transposed, "rows": rows, "contrast": abs(contrast),
            "esf": esf, "oversample": oversample, "line": (float(slope), float(intercept), transposed)}


def width_10_90(res: dict[str, Any]) -> float:
    """ESF 10-90 % rise distance in pixels, from an esfr() result."""
    e = res["esf"]
    lo, hi = np.median(e[: len(e) // 8]), np.median(e[-len(e) // 8:])
    if hi < lo:
        e, lo, hi = -e, -lo, -hi
    t = (e - lo) / (hi - lo)
    i10 = int(np.argmax(t >= 0.1))
    i90 = int(np.argmax(t >= 0.9))
    return float((i90 - i10) / res["oversample"])
