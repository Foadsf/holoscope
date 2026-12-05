"""Geometry stability over the G-SHAKE runs (after the fact; the phone was moved at about 01:28, before them).

Gravity direction from the accelerometer in srec1 (02:00) and in lled2b1 (02:08, docs/evidence/G-LED/2026-12-05-led2b on
#39), the analysis scene of scene1 (01:46) against srec1, and the first RAW frames of soff4 (01:56) and slucky1 (02:00).
usage: geom_check.py SHAKE_DIR LED2B_DIR   (the run directories as pulled; captures and DNGs are not committed)
"""
import json
import sys
from pathlib import Path

import numpy as np

from holoscope import dng
from holoscope.capture import read_capture
from holoscope.gates.shake import half_grey, phase_shift


def cap(d: Path, run: str):
    rep = json.loads((d / f"report_{run}.json").read_text(encoding="utf-8"))
    return read_capture(d / rep["files"]["capture"])


def gravity(c) -> np.ndarray:
    a = np.array([e.v[:3] for e in c.sensors if e.type == 1]).mean(0)
    return a / np.linalg.norm(a)


def first_raw(d: Path, run: str) -> np.ndarray:
    rep = json.loads((d / f"report_{run}.json").read_text(encoding="utf-8"))
    f = rep["raw"]["frames"][0]
    return half_grey(dng.read(d / f["dng"])[1], f["black"])


def ncc(a: np.ndarray, b: np.ndarray) -> float:
    za, zb = (a - a.mean()) / a.std(), (b - b.mean()) / b.std()
    return float((za * zb).mean())


def main(shake_dir: str, led_dir: str) -> int:
    sd, ld = Path(shake_dir), Path(led_dir)
    g1, g2 = gravity(cap(sd, "srec1")), gravity(cap(ld, "lled2b1"))
    print("gravity angle srec1 -> lled2b1 deg", round(float(np.degrees(np.arccos(np.clip(g1 @ g2, -1, 1)))), 3),
          "tilt deg", round(float(np.degrees(np.arccos(abs(g1[2])))), 2))
    a = np.mean([f.image().astype(float) for f in cap(sd, "scene1").frames], 0)
    b = np.mean([f.image().astype(float) for f in cap(sd, "srec1").frames[:10]], 0)
    print("scene1 -> srec1 NCC", round(ncc(a, b), 4), "shift", phase_shift(a, b))
    r4, rl = first_raw(sd, "soff4"), first_raw(sd, "slucky1")
    print("soff4 -> slucky1 RAW NCC", round(ncc(r4, rl), 4), "shift", phase_shift(r4, rl))
    return 0


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:3]))
