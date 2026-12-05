"""Gravity direction (accelerometer mean of a `record` capture with the IMU) at a run's start and end reference, and
the angle between them; a geometry change above the threshold stated in the evidence voids the run.
usage: grav_cmp.py DIR RUN_START RUN_END   (the run directory as pulled; captures are not committed)
"""
import json
import sys
from pathlib import Path

import numpy as np

from holoscope.capture import read_capture


def gravity(d: Path, run: str) -> tuple[np.ndarray, int]:
    rep = json.loads((d / f"report_{run}.json").read_text(encoding="utf-8"))
    acc = [e.v[:3] for e in read_capture(d / rep["files"]["capture"]).sensors if e.type == 1]
    a = np.array(acc).mean(0)
    return a / np.linalg.norm(a), len(acc)


def main(d: str, a: str, b: str) -> int:
    (ga, na), (gb, nb) = gravity(Path(d), a), gravity(Path(d), b)
    ang = float(np.degrees(np.arccos(np.clip(ga @ gb, -1, 1))))
    print(f"{a} -> {b}: {ang:.3f} deg ({na}/{nb} accelerometer samples), gravity at start {np.round(ga, 4).tolist()}")
    return 0


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:4]))
