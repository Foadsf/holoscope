"""Halo under an overlay mark (issue #123), measured on a phone screenshot.

Usage:
  halo_bands.py ring <screenshot.png> <cx> <cy> <r>      the level's ring: centre and radius in screen px
  halo_bands.py frame <screenshot.png>                    the stitch frame's top edge (found by its yellow)

The halo is OVERLAY_HALO (0xAA000000) drawn HALO_DP wider than the mark on each side. Composited in sRGB, it leaves
1 - 0xAA/255 = 0.333 of the image's value under it. The script compares the median value (mean of R, G, B, 0..255) of
a band just outside the mark (halo only) with a band farther out (the image alone): ratio ~0.33 with a halo, ~1
without. Medians over the whole ring, or along the whole edge, so the bubble, the text pill and peaking dots do not
decide. It also prints the WCAG contrast of the mark band against the band next to it.
"""
from __future__ import annotations

import sys

import numpy as np
from PIL import Image


def lum(v: float) -> float:
    c = v / 255.0
    c = c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4
    return c  # grey: R = G = B


def contrast(a: float, b: float) -> float:
    la, lb = lum(a), lum(b)
    return (max(la, lb) + 0.05) / (min(la, lb) + 0.05)


def report(mark: np.ndarray, halo: np.ndarray, image: np.ndarray) -> None:
    m, h, i = float(np.median(mark)), float(np.median(halo)), float(np.median(image))
    print(f"mark {m:.1f}  next-to-mark band {h:.1f}  image band {i:.1f}  ratio next/image {h / max(i, 1e-6):.3f}  "
          f"contrast mark:next {contrast(m, h):.2f}")


def main(argv: list[str]) -> int:
    kind, path = argv[1], argv[2]
    v = np.asarray(Image.open(path).convert("RGB"), dtype=np.float64).mean(axis=2)
    if kind == "ring":
        cx, cy, r = (float(a) for a in argv[3:6])
        yy, xx = np.mgrid[0:v.shape[0], 0:v.shape[1]]
        d = np.abs(np.hypot(xx - cx, yy - cy) - r)
        mark, near, far = d <= 0.8, (d >= 2.5) & (d <= 5.5), (d >= 9) & (d <= 15)
        report(v[mark], v[near], v[far])
        # per 45-degree sector (0 = right, counter-clockwise on screen): the ring against what lies next to it
        ang = (np.degrees(np.arctan2(cy - yy, xx - cx)) + 360) % 360
        out = []
        for s in range(0, 360, 45):
            sec = (ang >= s) & (ang < s + 45)
            m, n = float(np.median(v[mark & sec])), float(np.median(v[near & sec]))
            out.append(f"{s}:{contrast(m, n):.2f}")
        print("sector contrast mark:next  " + "  ".join(out))
        return 0
    rgb = np.asarray(Image.open(path).convert("RGB"), dtype=np.int32)
    x0, x1 = rgb.shape[1] // 6, rgb.shape[1] * 5 // 6
    yellow = ((rgb[:, x0:x1, 0] > 200) & (rgb[:, x0:x1, 1] > 150) & (rgb[:, x0:x1, 2] < 90)).mean(axis=1)
    rows = np.where(yellow > 0.8)[0]
    if rows.size == 0:
        print("not judged: no frame edge found")
        return 0
    top = rows[rows < rows[0] + 40]  # the first edge from the top
    yc = (top[0] + top[-1]) / 2.0
    half = (top[-1] - top[0] + 1) / 2.0
    def band(lo: float, hi: float) -> np.ndarray:
        ys = [y for y in range(v.shape[0]) if lo <= abs(y - yc) - half <= hi]
        return v[ys, x0:x1]
    report(v[top[0]:top[-1] + 1, x0:x1], band(1.5, 4.0), band(12, 20))
    print(f"edge rows {top[0]}..{top[-1]}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
