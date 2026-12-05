"""False-STALE rate from accelerometer noise: the angle between the gravity directions of photos taken with the phone
unmoved, every reading in turn as the reference (as a pose fitted at that moment would hold it), against
POSE_STALE_DEG. Usage: python rest_angles.py [dir]."""
import glob
import itertools
import json
import math
import sys
from pathlib import Path

POSE_STALE_DEG = 0.5  # Calibration.POSE_STALE_DEG


def unit(v):
    n = math.sqrt(sum(x * x for x in v))
    return [x / n for x in v]


def angle(a, b):
    return math.degrees(math.acos(max(-1.0, min(1.0, sum(x * y for x, y in zip(a, b))))))


d = Path(sys.argv[1] if len(sys.argv) > 1 else Path(__file__).parent)
g = [unit(json.loads(Path(f).read_text(encoding="utf-8"))["image"]["gravity_down"])
     for f in sorted(glob.glob(str(d / "report_gs3r*.json")))]
pairs = [angle(a, b) for a, b in itertools.combinations(g, 2)]
steps = [angle(a, b) for a, b in zip(g, g[1:])]
print(f"readings {len(g)}, pairs {len(pairs)}")
print(f"largest angle between two readings {max(pairs):.3f} deg, median {sorted(pairs)[len(pairs) // 2]:.3f} deg")
print(f"pairs beyond {POSE_STALE_DEG} deg (false STALE): {sum(p > POSE_STALE_DEG for p in pairs)} of {len(pairs)}")
print(f"between consecutive readings: largest {max(steps):.3f} deg, median {sorted(steps)[len(steps) // 2]:.3f} deg")
