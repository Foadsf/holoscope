"""Ripple after a tap that changes a tab's fill (issue #123): mean grey level of a screen region per recorded frame.

Usage: ripple_frames.py <screenrecord.mp4> <x0> <y0> <x1> <y1> <out.csv>   (region in the recording's pixels)

The tab's fill goes from transparent to the accent colour on the tap. The change frame is the first frame past the
midpoint between the first frame's level and the final level (median of the last 0.5 s). The ripple time is how long,
after the change frame, the level stays more than THRESH grey levels from the final one: a ripple left on the new fill
lightens it and fades; a ripple dropped with the old drawable leaves the new fill flat at once.
"""
from __future__ import annotations

import csv
import sys

import cv2
import numpy as np

THRESH = 3.0


def main(argv: list[str]) -> int:
    path, (x0, y0, x1, y1), out = argv[1], (int(v) for v in argv[2:6]), argv[6]
    cap = cv2.VideoCapture(path)
    rows = []
    while True:
        ok, frame = cap.read()
        if not ok:
            break
        t_ms = cap.get(cv2.CAP_PROP_POS_MSEC)
        grey = cv2.cvtColor(frame[y0:y1, x0:x1], cv2.COLOR_BGR2GRAY)
        rows.append((t_ms, float(grey.mean())))
    if len(rows) < 3:
        print(f"not judged: {len(rows)} frames")
        return 0
    t = np.array([r[0] for r in rows])
    m = np.array([r[1] for r in rows])
    final = float(np.median(m[t >= t[-1] - 500]))
    mid = (m[0] + final) / 2
    up = final > m[0]
    k = next((i for i in range(len(m)) if (m[i] > mid if up else m[i] < mid)), None)
    with open(out, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["t_ms", "mean_grey"])
        w.writerows((f"{a:.1f}", f"{b:.2f}") for a, b in rows)
    if k is None:
        print(f"not judged: no change (first {m[0]:.1f}, final {final:.1f})")
        return 0
    off = [i for i in range(k, len(m)) if abs(m[i] - final) > THRESH]
    last = off[-1] if off else None
    ripple_ms = (t[last] - t[k]) if last is not None else 0.0
    print(f"frames {len(m)}; first {m[0]:.1f}; final {final:.1f}; change at {t[k]:.0f} ms; "
          f"frames off final by > {THRESH}: {len(off)}; ripple {ripple_ms:.0f} ms after the change; "
          f"max over final {max(m[k:] - final):.1f}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
