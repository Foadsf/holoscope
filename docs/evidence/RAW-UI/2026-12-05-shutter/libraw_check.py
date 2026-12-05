"""Cross-check of the app's RAW/HDR preview PNG against LibRaw's rendering of the same merged DNG.

Usage: python -I libraw_check.py <dng> <preview.png> [--hdr]
Prints JSON: sizes, frame-mean R/G and B/G (linear) of both, their relative difference, and the Pearson correlation of
mean-normalised luminance (HDR: on pixels LibRaw does not clip). Plan: libraw_check_plan.md (written before the run was read).
"""
import json
import sys

import numpy as np
import rawpy
from PIL import Image


def lin(a):
    a = a.astype(np.float64) / 255.0
    return np.where(a <= 0.04045, a / 12.92, ((a + 0.055) / 1.055) ** 2.4)


def main():
    dng, png = sys.argv[1], sys.argv[2]
    hdr = "--hdr" in sys.argv
    with rawpy.imread(dng) as r:
        lr = r.postprocess(use_camera_wb=True, half_size=True, output_color=rawpy.ColorSpace.sRGB,
                           gamma=(2.4, 12.92), no_auto_bright=True, output_bps=8, user_flip=0)
    app = np.asarray(Image.open(png).convert("RGB"))
    out = {"libraw_size": list(lr.shape[:2]), "app_size": list(app.shape[:2])}
    h, w = min(lr.shape[0], app.shape[0]), min(lr.shape[1], app.shape[1])
    a, b = lin(app[:h, :w]), lin(lr[:h, :w])
    mask = np.ones((h, w), bool)
    if hdr:
        mask = (lr[:h, :w] < 250).all(axis=2)
    out["pixels_used"] = float(mask.mean())

    def ratios(x):
        m = x[mask].mean(axis=0)
        return [m[0] / m[1], m[2] / m[1]]

    ra, rb = ratios(a), ratios(b)
    out["app_rg_bg"], out["libraw_rg_bg"] = ra, rb
    out["rel_diff_rg_bg"] = [ra[0] / rb[0] - 1, ra[1] / rb[1] - 1]
    ya = (a @ [0.2126, 0.7152, 0.0722])[mask]
    yb = (b @ [0.2126, 0.7152, 0.0722])[mask]
    out["mean_luma_app_over_libraw"] = float(ya.mean() / yb.mean())
    out["luma_correlation"] = float(np.corrcoef(ya / ya.mean(), yb / yb.mean())[0, 1])
    out["pass_size"] = out["libraw_size"] == out["app_size"]
    out["pass_balance"] = all(abs(d) <= 0.10 for d in out["rel_diff_rg_bg"])
    out["pass_structure"] = out["luma_correlation"] >= 0.95
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
