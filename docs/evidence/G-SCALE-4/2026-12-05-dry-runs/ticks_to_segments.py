"""Host side of the G-SCALE-4 dry runs: tick positions of the card's mm ruler in a photo, fitted with the 1-D
projective model over the whole ruler, and the ends of intervals of given lengths as preview-buffer-normalised
coordinates (u = (x + 0.5) / W), for the calibrate intent's segments extra.
Usage: python -I gs4_ticks.py photo.png x0 y0 x1 y1 pitch_px start_mm len_mm [len_mm ...]"""
import sys
from pathlib import Path

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[4] / "python"))
from holoscope.calib import luma, ruler_ticks  # noqa: E402

png, x0, y0, x1, y1, pitch_px, start_mm = sys.argv[1], *map(float, sys.argv[2:8])
lengths = [float(v) for v in sys.argv[8:]]
img = np.asarray(Image.open(png))
H, W = img.shape[:2]
r = ruler_ticks(luma(img), (x0, y0), (x1, y1), 6.0, pitch_px, 0.5, "mm")
c = np.linalg.norm(r.points - r.points[0], axis=1)
s = r.index
A = np.stack([s, np.ones_like(s), -s * c], 1)
(ka, kb, kq), *_ = np.linalg.lstsq(A, c, rcond=None)
res = c - (ka * s + kb) / (kq * s + 1)
u = (r.points[-1] - r.points[0]) / np.linalg.norm(r.points[-1] - r.points[0])
rms = float(np.sqrt((res ** 2).mean()))
print(f"# {len(c)} ticks, index {s.min():.0f}..{s.max():.0f}, fit rms {rms:.2f} px", file=sys.stderr)


def at(index: float) -> np.ndarray:
    return r.points[0] + (ka * index + kb) / (kq * index + 1) * u


segs = []
i0 = start_mm / 0.5
for L in lengths:
    a, b = at(i0), at(i0 + L / 0.5)
    segs.append(f"{(a[0] + 0.5) / W:.6f},{(a[1] + 0.5) / H:.6f},{(b[0] + 0.5) / W:.6f},{(b[1] + 0.5) / H:.6f},{L:g}")
    print(f"# {L:g} mm: {np.linalg.norm(b - a):.1f} photo px", file=sys.stderr)
print(";".join(segs))
