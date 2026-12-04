"""Classical baselines the learned models must beat (docs/gates/NN.md), as simple reference versions.

- merge_raw: noise-model RAW burst merge. Global alignment in whole Bayer cells, then a per-pixel robust average
  whose weights compare each frame with the reference against the noise the noise model predicts (so a static
  scene gets the plain average and the full sqrt(N) gain, and moving or misaligned content falls back to the
  reference). Stands in for hs-capture's G-RAW-3 merge until that lands.
- kr_sr: multi-frame super-resolution by kernel regression on the Bayer samples (after Wronski et al., "Handheld
  multi-frame super-resolution", SIGGRAPH 2019), simplified: global sub-pixel alignment and isotropic Gaussian
  kernels per colour, no anisotropic kernels and no local robustness. Output RGB on a 2x grid.

Geometry (shared with simraw): sensor pixel x maps to 2x-grid coordinate 2x + 0.5; a frame with shift d shows the
scene moved by d, so its sample at x belongs to reference coordinate x - d. Mosaics are RGGB.
"""
from __future__ import annotations

import numpy as np

from .simraw import Noise, pack, unpack

# --------------------------------------------------------------------------------------------- alignment


def _green(raw: np.ndarray) -> np.ndarray:
    p = pack(raw.astype(np.float64))
    return 0.5 * (p[1] + p[2])


def _box(img: np.ndarray, r: int) -> np.ndarray:
    """Mean over a (2r+1)^2 box with edge replication."""
    k = 2 * r + 1
    p = np.pad(img, [(0, 0)] * (img.ndim - 2) + [(r, r), (r, r)], mode="edge")
    c = np.cumsum(np.cumsum(p, axis=-1), axis=-2)
    c = np.pad(c, [(0, 0)] * (img.ndim - 2) + [(1, 0), (1, 0)])
    return (c[..., k:, k:] - c[..., :-k, k:] - c[..., k:, :-k] + c[..., :-k, :-k]) / (k * k)


def _phase_corr(a: np.ndarray, b: np.ndarray) -> tuple[float, float]:
    """Integer shift (dx, dy) such that b(x) ~ a(x - d)."""
    win = np.outer(np.hanning(a.shape[0]), np.hanning(a.shape[1]))
    fa, fb = np.fft.fft2((a - a.mean()) * win), np.fft.fft2((b - b.mean()) * win)
    r = fb * np.conj(fa)
    r /= np.abs(r) + 1e-12
    c = np.real(np.fft.ifft2(r))
    iy, ix = np.unravel_index(np.argmax(c), c.shape)
    dy = iy if iy <= a.shape[0] // 2 else iy - a.shape[0]
    dx = ix if ix <= a.shape[1] // 2 else ix - a.shape[1]
    return float(dx), float(dy)


def _shift_bilinear(img: np.ndarray, dx: float, dy: float) -> np.ndarray:
    """img sampled at (x + dx, y + dy), edges replicated."""
    h, w = img.shape
    yy, xx = np.mgrid[:h, :w].astype(np.float64)
    x = np.clip(xx + dx, 0, w - 1.000001)
    y = np.clip(yy + dy, 0, h - 1.000001)
    x0, y0 = np.floor(x).astype(int), np.floor(y).astype(int)
    fx, fy = x - x0, y - y0
    return ((1 - fy) * ((1 - fx) * img[y0, x0] + fx * img[y0, x0 + 1])
            + fy * ((1 - fx) * img[y0 + 1, x0] + fx * img[y0 + 1, x0 + 1]))


def estimate_shifts(frames: np.ndarray, iters: int = 5) -> np.ndarray:
    """Global sub-pixel shift (dx, dy) of every frame against frame 0, in sensor pixels (phase correlation on the
    half-resolution green, then Lucas-Kanade refinement)."""
    g0 = _box(_green(frames[0]), 1)
    gy, gx = np.gradient(g0)
    m = 4
    sl = (slice(m, -m), slice(m, -m))
    a11, a12, a22 = (gx[sl] ** 2).sum(), (gx[sl] * gy[sl]).sum(), (gy[sl] ** 2).sum()
    det = a11 * a22 - a12 * a12
    out = np.zeros((len(frames), 2))
    for i in range(1, len(frames)):
        gi = _box(_green(frames[i]), 1)
        dx, dy = _phase_corr(g0, gi)
        for _ in range(iters):
            warped = _shift_bilinear(gi, dx, dy)  # gi(x + d) ~ g0(x)
            e = (warped - g0)[sl]
            if det <= 1e-9:
                break
            bx, by = (e * gx[sl]).sum(), (e * gy[sl]).sum()
            ddx = (a22 * bx - a12 * by) / det
            ddy = (a11 * by - a12 * bx) / det
            dx, dy = dx - ddx, dy - ddy
            if abs(ddx) + abs(ddy) < 1e-3:
                break
        out[i] = (2 * dx, 2 * dy)  # half-resolution green -> sensor pixels
    return out


# --------------------------------------------------------------------------------------------- RAW merge


def merge_raw(frames: np.ndarray, noise: Noise, shifts: np.ndarray | None = None, k: float = 3.0,
              radius: int = 2) -> tuple[np.ndarray, np.ndarray]:
    """Merge an RGGB burst (N, H, W) onto frame 0. Returns the merged mosaic (H, W) and the effective number of
    frames per pixel (H, W), N_eff = (sum w)^2 / sum w^2, from which the merged noise is var / N_eff."""
    frames = np.asarray(frames, np.float64)
    if shifts is None:
        shifts = estimate_shifts(frames)
    ref = pack(frames[0])
    var_ref = noise.var(_box(ref, radius))
    num, wsum, w2sum = ref.copy(), np.ones_like(ref), np.ones_like(ref)
    nbox = (2 * radius + 1) ** 2
    for i in range(1, len(frames)):
        # Whole Bayer cells only (2 sensor pixels) so the colour phase is kept.
        cx, cy = int(np.round(shifts[i, 0] / 2)), int(np.round(shifts[i, 1] / 2))
        p = pack(frames[i])
        p = np.roll(p, (-cy, -cx), axis=(1, 2))
        if cy > 0:
            p[:, -cy:, :] = ref[:, -cy:, :]
        elif cy < 0:
            p[:, :-cy, :] = ref[:, :-cy, :]
        if cx > 0:
            p[:, :, -cx:] = ref[:, :, -cx:]
        elif cx < 0:
            p[:, :, :-cx] = ref[:, :, :-cx]
        d = _box(p - ref, radius)
        sd2 = 2 * var_ref / nbox  # variance of the box-mean of a difference of two noisy frames
        w = np.minimum(1.0, (k * k * sd2) / np.maximum(d * d, 1e-12))
        num += w * p
        wsum += w
        w2sum += w * w
    return unpack(num / wsum), unpack(wsum * wsum / w2sum)


def merged_sigma(merged: np.ndarray, neff: np.ndarray, noise: Noise) -> np.ndarray:
    """Per-pixel noise std of a merged mosaic predicted by the noise model."""
    sig = unpack(_box(pack(merged), 1))
    return np.sqrt(noise.var(sig) / np.maximum(neff, 1.0))


# --------------------------------------------------------------------------------------------- kernel regression SR


def kr_sr(frames: np.ndarray, shifts: np.ndarray | None = None, scale: int = 2, sigma_g: float = 0.9,
          sigma_rb: float = 1.2) -> np.ndarray:
    """Kernel-regression super-resolution of an RGGB burst (N, H, W) onto a scale x grid. Returns (3, sH, sW).
    sigma_* are the Gaussian kernel std in output pixels; where too few samples fall within a kernel, a kernel
    twice as wide fills in."""
    frames = np.asarray(frames, np.float64)
    n, h, w = frames.shape
    if shifts is None:
        shifts = estimate_shifts(frames) if n > 1 else np.zeros((1, 2))
    oh, ow = scale * h, scale * w
    yy, xx = np.mgrid[:h, :w].astype(np.float64)
    cfa = np.empty((h, w), int)
    cfa[0::2, 0::2], cfa[0::2, 1::2], cfa[1::2, 0::2], cfa[1::2, 1::2] = 0, 1, 1, 2
    out = np.zeros((3, oh, ow))
    for c in range(3):
        sig = sigma_g if c == 1 else sigma_rb
        acc = {s: (np.zeros(oh * ow), np.zeros(oh * ow)) for s in (sig, 2 * sig)}
        mask = cfa == c
        for i in range(n):
            u = scale * (xx[mask] - shifts[i, 0]) + (scale - 1) / 2  # 2x: u = 2x + 0.5
            v = scale * (yy[mask] - shifts[i, 1]) + (scale - 1) / 2
            val = frames[i][mask]
            iu, iv = np.round(u).astype(int), np.round(v).astype(int)
            for s, (num, den) in acc.items():
                r = int(np.ceil(2 * s))
                for oy in range(-r, r + 1):
                    for ox in range(-r, r + 1):
                        tu, tv = iu + ox, iv + oy
                        ok = (tu >= 0) & (tu < ow) & (tv >= 0) & (tv < oh)
                        d2 = (tu - u) ** 2 + (tv - v) ** 2
                        wgt = np.exp(-d2 / (2 * s * s)) * ok
                        idx = np.where(ok, tv * ow + tu, 0)
                        num += np.bincount(idx, weights=wgt * val, minlength=oh * ow)
                        den += np.bincount(idx, weights=wgt, minlength=oh * ow)
        (n1, d1), (n2, d2_) = acc[sig], acc[2 * sig]
        fine = n1 / np.maximum(d1, 1e-12)
        coarse = n2 / np.maximum(d2_, 1e-12)
        t = np.clip(d1 / 0.5, 0, 1)  # trust the fine kernel once it holds half a sample's weight
        out[c] = (t * fine + (1 - t) * coarse).reshape(oh, ow)
    return out
