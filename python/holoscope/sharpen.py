"""Blur measurement and sharpening checks for Photo's RAW merge (PSF-SHARP).

Slanted edge (ISO 12233 style) on the card's dark square: the square is found in the image, not placed by hand. Its
left edge measures the blur (a radially symmetric Gaussian PSF, sigma in full-resolution pixels); its top edge is held
out and only judges (MTF50, overshoot). The same code reads a merged DNG (linear, demosaicked here with
Malvar-He-Cutler like the app) or a rendered photo PNG (sRGB, linearised).

    python -m holoscope.sharpen psf MERGED.dng [--edge left] [--focus-d D]   -> the PSF entry (JSON)
    python -m holoscope.sharpen edge PHOTO.png|DNG [--edge top]              -> MTF50, overshoot (JSON)
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path
from typing import Any

import numpy as np

PSF_EDGE, HELD_OUT_EDGE = "right", "bottom"  # revision 2: the two sides with no printed scale beside them
FIT_HALF_WIDTH = 24.0  # px either side of the edge for the Gaussian (erf) fit
Y_W = (0.2126, 0.7152, 0.0722)  # luminance of (white-balanced) RGB, as the app's sharpening uses it


# ------------------------------------------------------------------ images


def mhc_demosaic(cfa: np.ndarray, pattern: str) -> np.ndarray:
    """Malvar-He-Cutler (2004) linear demosaic of a CFA image (pattern e.g. 'RGGB'): H x W x 3 float."""
    from scipy import ndimage  # the measuring tools need scipy; the kernel design (the core's reference) does not

    k_g = np.array([[0, 0, -1, 0, 0], [0, 0, 2, 0, 0], [-1, 2, 4, 2, -1], [0, 0, 2, 0, 0], [0, 0, -1, 0, 0]]) / 8
    k_rb_row = np.array([[0, 0, .5, 0, 0], [0, -1, 0, -1, 0], [-1, 4, 5, 4, -1], [0, -1, 0, -1, 0], [0, 0, .5, 0, 0]]) / 8
    k_rb_col = k_rb_row.T
    k_rb_diag = np.array([[0, 0, -1.5, 0, 0], [0, 2, 0, 2, 0], [-1.5, 0, 6, 0, -1.5], [0, 2, 0, 2, 0],
                          [0, 0, -1.5, 0, 0]]) / 8
    h, w = cfa.shape
    mask = {c: np.zeros((h, w), bool) for c in "RGB"}
    for i, c in enumerate(pattern):
        mask[c][(i // 2)::2, (i % 2)::2] = True
    conv = lambda k: ndimage.convolve(cfa, k, mode="mirror")  # noqa: E731
    g_at = conv(k_g)
    rb_row, rb_col, rb_diag = conv(k_rb_row), conv(k_rb_col), conv(k_rb_diag)
    out = np.zeros((h, w, 3), np.float64)
    r_rows = np.zeros((h, w), bool)
    b_rows = np.zeros((h, w), bool)
    r_rows[np.where(mask["R"].any(axis=1))[0], :] = True
    b_rows[np.where(mask["B"].any(axis=1))[0], :] = True
    # G
    out[..., 1] = np.where(mask["G"], cfa, g_at)
    # R: at R itself; at G in an R row (row filter), at G in a B row (column filter); at B (diagonal)
    out[..., 0] = np.where(mask["R"], cfa, np.where(mask["G"] & r_rows, rb_row,
                                                    np.where(mask["G"] & b_rows, rb_col, rb_diag)))
    out[..., 2] = np.where(mask["B"], cfa, np.where(mask["G"] & b_rows, rb_row,
                                                    np.where(mask["G"] & r_rows, rb_col, rb_diag)))
    return out


def load_dng_luma(path: Path) -> tuple[np.ndarray, dict[str, Any]]:
    """A DNG's linear luminance: black removed, scaled to white level 1, white-balanced (AsShotNeutral), MHC."""
    import rawpy

    with rawpy.imread(str(path)) as r:
        raw = r.raw_image_visible.astype(np.float64)
        black = np.array(r.black_level_per_channel, np.float64)
        white = float(r.white_level)
        colors = r.raw_colors_visible
        desc = r.color_desc.decode()
        pattern = "".join(desc[c] for c in r.raw_pattern.flatten())
        wb = np.array(r.camera_whitebalance[:3], np.float64)
    blk = black[colors]
    cfa = np.clip((raw - blk) / (white - blk), 0, None)

    gains = {"R": wb[0] / wb[1], "G": 1.0, "B": wb[2] / wb[1]}
    # white balance on the CFA sites, then demosaic (as the app's core::demosaic_mhc does)
    site = np.array([gains[desc[c]] for c in range(len(desc))])
    rgb = mhc_demosaic(cfa * site[colors], pattern)
    y = rgb @ np.array(Y_W)
    return y, {"pattern": pattern, "gains": gains, "size": list(cfa.shape)}


def load_png_luma(path: Path) -> np.ndarray:
    """A rendered photo's luminance, sRGB decoded to linear."""
    from PIL import Image

    a = np.asarray(Image.open(path).convert("RGB"), np.float64) / 255
    lin = np.where(a <= 0.04045, a / 12.92, ((a + 0.055) / 1.055) ** 2.4)
    return lin @ np.array(Y_W)


def load_luma(path: Path) -> tuple[np.ndarray, dict[str, Any]]:
    if path.suffix.lower() == ".dng":
        return load_dng_luma(path)
    return load_png_luma(path), {"size": None}


# ------------------------------------------------------------------ the dark square, found


def find_dark_square(y: np.ndarray) -> dict[str, Any]:
    """The card's dark square: the largest dark component, about square, mostly filling its box, inside bright
    surroundings. Thresholds come from the image (its bright card level), not from positions."""
    from scipy import ndimage

    s = 8
    small = y[: y.shape[0] // s * s, : y.shape[1] // s * s].reshape(y.shape[0] // s, s, y.shape[1] // s, s).mean((1, 3))
    small = ndimage.uniform_filter(small, 3)
    bright = np.percentile(small, 90)
    best = None
    for frac in (0.75, 0.65, 0.55, 0.45):
        lab, n = ndimage.label(small < frac * bright)
        for i, sl in enumerate(ndimage.find_objects(lab), 1):
            hh, ww = sl[0].stop - sl[0].start, sl[1].stop - sl[1].start
            if hh < 20 or ww < 20 or not 0.7 < hh / ww < 1.4:
                continue
            if sl[0].start < 8 or sl[1].start < 8 or sl[0].stop > small.shape[0] - 8 or sl[1].stop > small.shape[1] - 8:
                continue  # touching the frame: not a square on the card
            fill = (lab[sl] == i).mean()
            if fill < 0.75:  # a rotated square fills less of its axis-aligned box (revision 1)
                continue
            ring = np.ones(small.shape, bool)
            ring[max(sl[0].start - 6, 0): sl[0].stop + 6, max(sl[1].start - 6, 0): sl[1].stop + 6] = False
            ring = ~ring
            ring[sl] = False  # a 6-cell frame around the box
            inside = small[sl][lab[sl] == i].mean()
            rv = small[ring]
            if (rv > frac * bright).mean() < 0.8:
                continue  # the square sits on the bright card
            outside = float(np.median(rv))
            if outside < 1.5 * inside:
                continue
            area = hh * ww
            if best is None or area > best["area"]:
                best = {"area": area, "box": [sl[0].start * s, sl[1].start * s, sl[0].stop * s, sl[1].stop * s],
                        "inside": float(inside), "outside": float(outside), "threshold_frac": frac}
        if best:
            break
    if best is None:
        raise ValueError("no dark square found")
    return best


def edge_roi(y: np.ndarray, box: list[int], edge: str) -> tuple[np.ndarray, bool]:
    """A strip across one edge of the square: its middle 60 % along the edge, +-80 px across it. Returns the strip
    with the edge running down its rows (vertical edge), and whether it was transposed."""
    t, l, b, r = box
    hh, ww = b - t, r - l
    a0, a1 = 0.2, 0.8
    m = 80  # revision 1: wide enough for the slant of a rotated square's edge
    # find_dark_square accepts a square 64 px from the frame: clamp the strip there, or a negative start wraps around
    if edge == "left":
        return y[t + int(a0 * hh): t + int(a1 * hh), max(l - m, 0): l + m], False
    if edge == "right":
        return y[t + int(a0 * hh): t + int(a1 * hh), max(r - m, 0): r + m], False
    if edge == "top":
        return y[max(t - m, 0): t + m, l + int(a0 * ww): l + int(a1 * ww)].T, True
    if edge == "bottom":
        return y[max(b - m, 0): b + m, l + int(a0 * ww): l + int(a1 * ww)].T, True
    raise ValueError(edge)


# ------------------------------------------------------------------ slanted edge


def slanted_edge(roi: np.ndarray, oversample: int = 4) -> dict[str, Any]:
    """ISO 12233-style: per row the edge's position (centroid of the row's derivative), a straight-line fit, every
    pixel's distance to that line binned at 1/oversample px (the ESF), its derivative (the LSF, Hamming window), the
    MTF; plus a Gaussian (erf) fit of the ESF and the overshoot past the bright plateau."""
    from scipy import ndimage, optimize, special

    rows, cols = roi.shape
    x = np.arange(cols)
    # revision 3: each row's edge is its sub-pixel 50 % crossing on rows smoothed over 9 lines (the dark square's
    # printed mesh pulls a derivative centroid off the edge), then a straight-line fit
    rs = ndimage.uniform_filter(roi, (9, 5), mode="nearest")  # for locating only; the ESF uses the strip as is
    mid = 0.5 * (np.percentile(rs, 5) + np.percentile(rs, 95))
    cent, ok_rows = [], []
    for k in range(rows):
        sgn = np.sign(rs[k] - mid)
        c = np.where(np.diff(sgn) != 0)[0]
        c = c[(c >= 3) & (c < cols - 4)]
        if c.size == 0:
            continue  # no crossing in this row
        # the crossing with the largest local contrast (ringing or texture can cross the middle too)
        i = int(c[np.argmax(np.abs(rs[k, c + 3] - rs[k, c - 3]))])
        a, b = rs[k, i], rs[k, i + 1]
        cent.append(i + (mid - a) / (b - a))
        ok_rows.append(k)
    if len(ok_rows) < rows // 2:
        raise ValueError("edge not found in most rows")
    fit = np.polyfit(np.array(ok_rows), np.array(cent), 1)
    pos = np.polyval(fit, np.arange(rows))
    dist = (x[None, :] - pos[:, None]).ravel()
    vals = roi.ravel()
    lo, hi = -cols / 2 + 4, cols / 2 - 4
    keep = (dist > lo) & (dist < hi)
    dist, vals = dist[keep], vals[keep]
    nb = int((hi - lo) * oversample)
    idx = np.clip(((dist - lo) * oversample).astype(int), 0, nb - 1)
    cnt = np.bincount(idx, minlength=nb)
    esf = np.bincount(idx, vals, minlength=nb) / np.maximum(cnt, 1)
    filled = cnt > 0
    xs = lo + (np.arange(nb) + 0.5) / oversample
    esf = np.interp(xs, xs[filled], esf[filled])
    dark_first = esf[: nb // 4].mean() < esf[-nb // 4:].mean()
    if not dark_first:
        esf, xs_ = esf[::-1], xs
    else:
        xs_ = xs
    lsf = np.diff(esf) * np.hamming(nb - 1)
    mtf = np.abs(np.fft.rfft(lsf))
    mtf /= mtf[0]
    f = np.fft.rfftfreq(nb - 1, d=1 / oversample)  # cycles per pixel
    below = np.where(mtf < 0.5)[0]
    if below.size:
        i = below[0]
        # MTF already below 0.5 at the first bin: the crossing is at (or below) zero frequency, not wrapped
        # to the last bin (gates/sfr.py:_crossing returns 0.0 for the same case)
        mtf50 = float(f[0]) if i == 0 else float(f[i - 1] + (0.5 - mtf[i - 1]) * (f[i] - f[i - 1])
                                              / (mtf[i] - mtf[i - 1])) if mtf[i] != mtf[i - 1] else float(f[i])
    else:
        mtf50 = float("nan")
    dark = float(np.median(esf[: nb // 5]))
    bright = float(np.median(esf[-nb // 5:]))
    step = bright - dark
    overshoot = float(max(0.0, esf.max() - bright) / step) if step > 0 else float("nan")
    undershoot = float(max(0.0, dark - esf.min()) / step) if step > 0 else float("nan")

    def model(xx, a, b, x0, s):
        return a + b * 0.5 * (1 + special.erf((xx - x0) / (math.sqrt(2) * s)))

    near = np.abs(xs_) <= FIT_HALF_WIDTH  # revision 2: the fit sees the edge, not slow light gradients across the strip
    try:
        p, _ = optimize.curve_fit(model, xs_[near], esf[near], p0=[dark, step, 0.0, 1.0], maxfev=20000)
        sigma = float(abs(p[3]))
        resid = float(np.sqrt(np.mean((model(xs_[near], *p) - esf[near]) ** 2)) / step)
    except RuntimeError:
        sigma, resid = float("nan"), float("nan")
    angle = float(math.degrees(math.atan(fit[0])))
    # the edge must sweep at least one pixel of phase over the rows, or the 1/4-px bins are not filled by the slant
    coverage = float(rows * abs(fit[0]))
    return {"valid": coverage >= 1.0, "phase_coverage_px": coverage, "mtf50_cy_px": mtf50, "overshoot": overshoot, "undershoot": undershoot, "sigma_px": sigma,
            "erf_fit_rms": resid, "edge_angle_deg": angle, "rows": rows, "step": step, "dark": dark,
            "bright": bright, "mtf": [[round(float(a), 4), round(float(b), 4)] for a, b in zip(f[:80], mtf[:80])]}


# ------------------------------------------------------------------ the sharpening filter (the app's C++ mirrors it)


def gaussian_otf(f: np.ndarray | float, sigma: float) -> np.ndarray:
    """OTF of a radially symmetric Gaussian PSF of sigma px at radial frequency f (cycles/px)."""
    return np.exp(-2 * math.pi ** 2 * sigma ** 2 * np.asarray(f) ** 2)


RADIAL_BINS = 64  # radial frequency bins over 0..0.5 cycles/px (the corners clamped to the last bin)
CROP = 512  # the centre crop whose spectrum stands for the image's
GRID = 128  # the frequency grid the kernel is designed on
KSIZE = 25  # kernel size
RANK = 4  # separable terms kept (eigen-decomposition of the symmetric kernel)
TARGET = 0.8  # deblur towards a Gaussian of TARGET x the measured sigma (no steep cut-off, so little ringing)
PRIOR_BAND = (0.02, 0.08)  # cycles/px where the image's 1/f^2 signal amplitude is fitted


def radial_power(y: np.ndarray, crop: int = CROP, bins: int = RADIAL_BINS) -> np.ndarray:
    """Radially averaged power of the image's centre crop (Hann window, mean removed), in units of variance per
    frequency sample: white noise of variance v gives v in every bin."""
    h, w = y.shape
    if crop < 2 or crop > min(h, w):
        raise ValueError(f"crop {crop} does not fit a {h}x{w} image")
    c = y[h // 2 - crop // 2: h // 2 + crop // 2, w // 2 - crop // 2: w // 2 + crop // 2].astype(np.float64)
    win1 = 0.5 - 0.5 * np.cos(2 * math.pi * np.arange(crop) / (crop - 1))
    win = np.outer(win1, win1)
    c = (c - c.mean()) * win
    p = np.abs(np.fft.fft2(c)) ** 2 / (win ** 2).sum()
    f = np.hypot(*np.meshgrid(np.fft.fftfreq(crop), np.fft.fftfreq(crop), indexing="ij"))
    idx = np.minimum((f / 0.5 * bins).astype(int), bins - 1)
    return np.bincount(idx.ravel(), p.ravel(), bins) / np.maximum(np.bincount(idx.ravel(), None, bins), 1)


def noise_from_spectrum(pobs: np.ndarray) -> float:
    """The merge's noise power: the median of the top eighth of radial bins, near Nyquist, where the blur leaves
    only noise."""
    v = np.sort(pobs[-max(1, len(pobs) // 8):])
    m = len(v)
    return float(v[m // 2] if m % 2 else 0.5 * (v[m // 2 - 1] + v[m // 2]))


def prior_amplitude(pobs: np.ndarray, pn: float, sigma: float) -> float:
    """A of the image's signal spectrum Ps = A / f^2: the median over PRIOR_BAND of (Pobs - Pn) / H^2 * f^2."""
    nb = len(pobs)
    fc = (np.arange(nb) + 0.5) / nb * 0.5
    h2 = gaussian_otf(fc, sigma) ** 2
    # a bin whose H^2 underflows to 0 says nothing about the signal (and x/0 = inf): left out, as in the core
    sel = (fc >= PRIOR_BAND[0]) & (fc <= PRIOR_BAND[1]) & (h2 > 0)
    if not sel.any():
        return 0.0
    v = np.clip(pobs[sel] - pn, 1e-30, None) / h2[sel] * fc[sel] ** 2
    v = np.sort(v)
    m = len(v)
    return float(v[m // 2] if m % 2 else 0.5 * (v[m // 2 - 1] + v[m // 2]))


def design_kernel(sigma: float, c: float) -> np.ndarray:
    """The KSIZE x KSIZE kernel of W = Ht H / (H^2 + c f^2) (Ht the Gaussian target, W(0) = 1) on a GRID x GRID
    frequency grid, its centre kept and scaled to sum 1."""
    fy, fx = np.meshgrid(np.fft.fftfreq(GRID), np.fft.fftfreq(GRID), indexing="ij")
    f = np.hypot(fx, fy)
    h = gaussian_otf(f, sigma)
    den = h ** 2 + c * f ** 2
    # where H^2 underflows to 0 with c = 0 the quotient is 0/0 or x/0: the signal is gone, pass nothing (as the core)
    w = np.divide(gaussian_otf(f, TARGET * sigma) * h, den, out=np.zeros_like(den), where=den > 0)
    w[0, 0] = 1.0
    k = np.fft.fftshift(np.real(np.fft.ifft2(w)))
    q = KSIZE // 2
    k = k[GRID // 2 - q: GRID // 2 + q + 1, GRID // 2 - q: GRID // 2 + q + 1]
    return k / k.sum()


def separable_terms(k: np.ndarray, rank: int = RANK) -> list[tuple[float, np.ndarray]]:
    """The symmetric kernel as sum(lambda_i v_i v_i^T) over the rank largest |lambda|, scaled so it sums to 1."""
    lam, vec = np.linalg.eigh(k)
    order = sorted(range(len(lam)), key=lambda i: (-abs(lam[i]), i))[:rank]
    terms = [(float(lam[i]), vec[:, i].copy()) for i in order]
    s = sum(lv * v.sum() ** 2 for lv, v in terms)
    return [(lv / s, v) for lv, v in terms]


def sharpen_filter(y: np.ndarray, sigma: float) -> dict[str, Any]:
    """Everything the app decides from the image: its spectrum, noise, prior, kernel and separable terms."""
    pobs = radial_power(y)
    pn = noise_from_spectrum(pobs)
    a = prior_amplitude(pobs, pn, sigma)
    if not (a > 0) or not math.isfinite(a):
        raise ValueError("no signal in the spectrum: the prior amplitude is zero (a flat or empty image)")
    c = pn / a
    k = design_kernel(sigma, c)
    return {"pobs": pobs, "pn": pn, "A": a, "c": c, "kernel": k, "terms": separable_terms(k)}


def apply_terms(y: np.ndarray, terms: list[tuple[float, np.ndarray]]) -> np.ndarray:
    from scipy import ndimage

    out = np.zeros_like(y, dtype=np.float64)
    for lv, v in terms:
        t = ndimage.correlate1d(y, v, axis=1, mode="mirror")
        out += lv * ndimage.correlate1d(t, v, axis=0, mode="mirror")
    return out

def measure(path: Path, edge: str) -> dict[str, Any]:
    y, meta = load_luma(path)
    sq = find_dark_square(y)
    roi, _ = edge_roi(y, sq["box"], edge)
    r = slanted_edge(roi)
    return {"file": path.name, "edge": edge, "square": sq, **meta, **r}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("psf")
    p.add_argument("image", type=Path)
    p.add_argument("--edge", default=PSF_EDGE)
    p.add_argument("--focus-d", type=float)
    e = sub.add_parser("edge")
    e.add_argument("image", type=Path)
    e.add_argument("--edge", default=HELD_OUT_EDGE)
    a = ap.parse_args(argv)
    r = measure(a.image, a.edge)
    if a.cmd == "psf":
        r = {"focus_d": a.focus_d, "sigma_px": r["sigma_px"], "edge": a.edge, "source": a.image.name,
             "erf_fit_rms": r["erf_fit_rms"], "mtf50_cy_px": r["mtf50_cy_px"], "square": r["square"]["box"]}
    else:
        r.pop("mtf", None)
    json.dump(r, sys.stdout, indent=1)
    print()
    return 0


if __name__ == "__main__":
    sys.exit(main())
