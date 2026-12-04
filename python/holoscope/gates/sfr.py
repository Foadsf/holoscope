"""Slanted-edge spatial frequency response (ISO 12233 e-SFR method), for G-RES and G-NN-RES-2.

sfr(roi) takes a 2-D region holding one straight edge within about 2-10 degrees of the column (or row) direction,
and returns frequencies (cycles per pixel of the roi's grid) and the MTF normalised at zero frequency:
 1. per row, the edge position is the centroid of the windowed first derivative;
 2. a straight line is fitted to those positions;
 3. every pixel is projected onto the edge normal and binned at 1/4 pixel (the oversampled edge spread function);
 4. the ESF is differentiated, Hamming-windowed about its peak and Fourier transformed; the transfer of the
    discrete derivative is divided out.
f_at(freq, mtf, level) gives the first frequency where the MTF falls to `level` (f10: 0.10, MTF50: 0.50).
Method check (python/tests/test_sfr.py): on synthetic edges of known Gaussian blur, f10 within 2 %.
"""
from __future__ import annotations

import numpy as np

OVERSAMPLE = 4


def _orient(roi: np.ndarray) -> np.ndarray:
    """Return the roi with the edge running roughly vertically (the gradient mostly along x)."""
    gy, gx = np.gradient(roi.astype(np.float64))
    return roi if np.abs(gx).sum() >= np.abs(gy).sum() else roi.T


def esf(roi: np.ndarray) -> tuple[np.ndarray, float]:
    """Oversampled edge spread function (bin width 1/OVERSAMPLE px) and the edge slope (px per row)."""
    a = _orient(np.asarray(roi, np.float64))
    h, w = a.shape
    d = np.diff(a, axis=1)
    x = np.arange(w - 1) + 0.5
    cents = []
    for r in range(h):
        row = np.abs(d[r])
        c0 = (row * x).sum() / max(row.sum(), 1e-12)
        win = np.exp(-0.5 * ((x - c0) / (w / 4)) ** 2)  # soft window about the first estimate
        rw = row * win
        cents.append((rw * x).sum() / max(rw.sum(), 1e-12))
    yy = np.arange(h, dtype=np.float64)
    slope, icpt = np.polyfit(yy, np.array(cents), 1)
    # Use a whole number of phase cycles so every 1/OVERSAMPLE bin is evenly populated.
    if abs(slope) > 1e-6:
        cycle = int(np.floor(abs(1.0 / slope)))
        if cycle >= 1:
            hn = (h // cycle) * cycle
            if hn >= cycle:
                a, yy = a[:hn], yy[:hn]
                h = hn
    X = np.arange(w, dtype=np.float64)[None, :] - (icpt + slope * yy)[:, None]
    dist = X * np.cos(np.arctan(slope))
    bins = np.round(dist * OVERSAMPLE).astype(int)
    bins -= bins.min()
    n = bins.max() + 1
    s = np.bincount(bins.ravel(), weights=a.ravel(), minlength=n)
    c = np.bincount(bins.ravel(), minlength=n)
    ok = c > 0
    idx = np.arange(n)
    e = np.interp(idx, idx[ok], s[ok] / c[ok])
    return e, float(slope)


def sfr(roi: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    e, _ = esf(roi)
    lsf = np.diff(e)
    if lsf.sum() < 0:
        lsf = -lsf
    n = len(lsf)
    peak = int(np.argmax(np.abs(lsf)))
    half = min(peak, n - 1 - peak)
    lsf = lsf[peak - half:peak + half + 1]
    lsf = lsf * np.hamming(len(lsf))
    m = len(lsf)
    spec = np.abs(np.fft.rfft(lsf, n=max(m, 256)))
    nf = max(m, 256)
    freq = np.fft.rfftfreq(nf, d=1.0 / OVERSAMPLE)  # cycles per pixel
    mtf = spec / spec[0]
    corr = np.sinc(freq / OVERSAMPLE)  # transfer of the one-bin difference
    mtf = mtf / np.maximum(corr, 1e-3)
    keep = freq <= 1.0
    return freq[keep], mtf[keep]


def f_at(freq: np.ndarray, mtf: np.ndarray, level: float) -> float:
    """First frequency at which mtf falls to `level` (linear interpolation); nan if it never does."""
    below = np.nonzero(mtf <= level)[0]
    if len(below) == 0:
        return float("nan")
    i = below[0]
    if i == 0:
        return float(freq[0])
    f0, f1, m0, m1 = freq[i - 1], freq[i], mtf[i - 1], mtf[i]
    return float(f0 + (m0 - level) * (f1 - f0) / (m0 - m1))
