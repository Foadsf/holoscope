"""The shutter's amber arc on a phone screenshot (issue #124): how many degrees it covers, and where it starts.

Usage: ring_arc.py <screenshot.png> <cx> <cy> <r>   (the arc's centre and radius in screen px)

Samples the circle of radius r (and r +- 3 px) at every degree, clockwise from the top. A degree is covered when an
accent-coloured pixel (R > 200, 140 < G < 215, B < 130) lies there. Prints the covered count and the covered run that
contains the top, as degrees clockwise from the top.
"""
from __future__ import annotations

import math
import sys

import numpy as np
from PIL import Image


def main(argv: list[str]) -> int:
    rgb = np.asarray(Image.open(argv[1]).convert("RGB"), dtype=np.int32)
    cx, cy, r = (float(a) for a in argv[2:5])
    cov = []
    for deg in range(360):
        a = math.radians(deg)
        hit = False
        for rr in (r - 3, r, r + 3):
            x, y = int(round(cx + rr * math.sin(a))), int(round(cy - rr * math.cos(a)))
            p = rgb[y, x]
            if p[0] > 200 and 140 < p[1] < 215 and p[2] < 130:
                hit = True
        cov.append(hit)
    n = sum(cov)
    # the run through the top (clockwise extent from 0, and counter-clockwise back from 0)
    fwd = next((d for d in range(360) if not cov[d]), 360)
    back = next((d for d in range(360) if not cov[(360 - 1 - d) % 360]), 360) if cov[0] else 0
    print(f"covered {n} of 360 degrees; run through the top: from -{back} to +{fwd} (clockwise from the top)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
