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
from scipy import ndimage, optimize, special

PSF_EDGE, HELD_OUT_EDGE = "right", "bottom"  # revision 2: the two sides with no printed scale beside them
FIT_HALF_WIDTH = 24.0  # px either side of the edge for the Gaussian (erf) fit
Y_W = (0.2126, 0.7152, 0.0722)  # luminance of (white-balanced) RGB, as the app's sharpening uses it


# ------------------------------------------------------------------ images


def mhc_demosaic(cfa: np.ndarray, pattern: str) -> np.ndarray:
    """Malvar-He-Cutler (2004) linear demosaic of a CFA image (pattern e.g. 'RGGB'): H x W x 3 float."""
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
    if edge == "left":
        return y[t + int(a0 * hh): t + int(a1 * hh), l - m: l + m], False
    if edge == "right":
        return y[t + int(a0 * hh): t + int(a1 * hh), r - m: r + m], False
    if edge == "top":
        return y[t - m: t + m, l + int(a0 * ww): l + int(a1 * ww)].T, True
    if edge == "bottom":
        return y[b - m: b + m, l + int(a0 * ww): l + int(a1 * ww)].T, True
    raise ValueError(edge)


# ------------------------------------------------------------------ slanted edge


def slanted_edge(roi: np.ndarray, oversample: int = 4) -> dict[str, Any]:
    """ISO 12233-style: per row the edge's position (centroid of the row's derivative), a straight-line fit, every
    pixel's distance to that line binned at 1/oversample px (the ESF), its derivative (the LSF, Hamming window), the
    MTF; plus a Gaussian (erf) fit of the ESF and the overshoot past the bright plateau."""
    rows, cols = roi.shape
    x = np.arange(cols)
    d = np.abs(np.diff(roi, axis=1))
    w = np.hamming(d.shape[1])
    cent = ((d * w) * (x[:-1] + 0.5)).sum(1) / np.maximum((d * w).sum(1), 1e-12)
    fit = np.polyfit(np.arange(rows), cent, 1)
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
        mtf50 = float(f[i - 1] + (0.5 - mtf[i - 1]) * (f[i] - f[i - 1]) / (mtf[i] - mtf[i - 1]))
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


# ------------------------------------------------------------------ Wiener (the reference the app's C++ mirrors)


def gaussian_otf(f: np.ndarray, sigma: float) -> np.ndarray:
    """OTF of a radially symmetric Gaussian PSF of sigma px at radial frequency f (cycles/px)."""
    return np.exp(-2 * math.pi ** 2 * sigma ** 2 * f ** 2)


RADIAL_BINS = 64  # radial frequency bins over 0..0.5 cycles/px (plus the corners, clamped to the last bin)
CROP = 512  # the centre crop whose spectrum stands for the image's
KSIZE = 11  # the sharpening kernel's size


def radial_power(y: np.ndarray, crop: int = CROP, bins: int = RADIAL_BINS) -> np.ndarray:
    """Radially averaged power of the image's centre crop (Hann window, mean removed), in units of variance per
    frequency sample: white noise of variance v gives v in every bin."""
    h, w = y.shape
    c = y[h // 2 - crop // 2: h // 2 + crop // 2, w // 2 - crop // 2: w // 2 + crop // 2].astype(np.float64)
    win = np.outer(np.hanning(crop), np.hanning(crop))
    c = (c - c.mean()) * win
    p = np.abs(np.fft.fft2(c)) ** 2 / (win ** 2).sum()
    f = np.hypot(*np.meshgrid(np.fft.fftfreq(crop), np.fft.fftfreq(crop), indexing="ij"))
    idx = np.minimum((f / 0.5 * bins).astype(int), bins - 1)
    return np.bincount(idx.ravel(), p.ravel(), bins) / np.maximum(np.bincount(idx.ravel(), None, bins), 1)


def noise_from_spectrum(pobs: np.ndarray) -> float:
    """The noise floor: the median power of the top eighth of radial bins (near Nyquist, where the blur leaves
    only noise). Used when no noise model is given."""
    return float(np.median(pobs[-max(1, len(pobs) // 8):]))


def wiener_response(sigma: float, pobs: np.ndarray, pn: float) -> np.ndarray:
    """Per radial bin: W = (1 - Pn / Pobs)+ / H, the Wiener filter with the signal spectrum taken from the image
    (Pobs = H^2 Ps + Pn). Where noise dominates it falls to 0, so noise is not boosted."""
    fc = (np.arange(len(pobs)) + 0.5) / len(pobs) * 0.5
    h = gaussian_otf(fc, sigma)
    return np.clip(1 - pn / np.maximum(pobs, 1e-30), 0, None) / h


def wiener_kernel(sigma: float, pobs: np.ndarray, pn: float, ksize: int = KSIZE, n: int = 64) -> np.ndarray:
    """The spatial kernel of the radial response on an n x n frequency grid, cropped to ksize x ksize and scaled to
    sum 1 (no change in brightness)."""
    wr = wiener_response(sigma, pobs, pn)
    fy, fx = np.meshgrid(np.fft.fftfreq(n), np.fft.fftfreq(n), indexing="ij")
    f = np.hypot(fx, fy)
    idx = np.minimum((f / 0.5 * len(wr)).astype(int), len(wr) - 1)
    k = np.real(np.fft.ifft2(wr[idx]))
    k = np.fft.fftshift(k)
    c = n // 2
    r = ksize // 2
    k = k[c - r: c + r + 1, c - r: c + r + 1]
    return k / k.sum()


def sharpen_luma(y: np.ndarray, kernel: np.ndarray) -> np.ndarray:
    return ndimage.convolve(y, kernel, mode="mirror")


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
