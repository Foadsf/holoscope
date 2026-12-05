"""Post-hoc diagnostic (not the planned check): HDR preview vs LibRaw at 16-bit linear output, to separate an
8-bit quantisation effect from a renderer error. Usage: python -I libraw_diag16.py <dng> <preview.png>"""
import sys

import numpy as np
import rawpy
from PIL import Image
from scipy.stats import spearmanr

dng, png = sys.argv[1], sys.argv[2]
with rawpy.imread(dng) as r:
    lr = r.postprocess(use_camera_wb=True, half_size=True, output_color=rawpy.ColorSpace.sRGB, gamma=(1, 1),
                       no_auto_bright=True, output_bps=16, user_flip=0).astype(np.float64)
a = np.asarray(Image.open(png).convert("RGB")).astype(np.float64) / 255
a = np.where(a <= 0.04045, a / 12.92, ((a + 0.055) / 1.055) ** 2.4)
print("libraw16 max %.0f, p99 %.0f" % (lr.max(), np.percentile(lr, 99)))
for name, x in (("app", a), ("libraw16", lr)):
    m = x.reshape(-1, 3).mean(0)
    print("%s R/G %.4f B/G %.4f" % (name, m[0] / m[1], m[2] / m[1]))
ya, yb = a @ [0.2126, 0.7152, 0.0722], lr @ [0.2126, 0.7152, 0.0722]
print("pearson luma (app toned vs libraw linear) %.4f" % np.corrcoef(ya.ravel(), yb.ravel())[0, 1])
print("spearman luma %.4f" % spearmanr(ya.ravel()[::7], yb.ravel()[::7]).correlation)