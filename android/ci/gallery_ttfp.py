"""Time to first pixel of the gallery viewer, from outside the app (the same probe for any build).

Each trial: force-stop, start the app, open the gallery, wait ``--settle`` s, find the cell of ``--name`` (the newest
photo without it), with ``--busy`` fling the grid down and back to queue its thumbnail decodes, tap the cell, then
poll raw screen captures until the mean luma of two bands of the viewer (rows 38-45 % and 55-62 % of the height, the
middle 60 % of the width: inside a landscape photo fitted to the width, clear of the name label and of the centred
loading text) exceeds ``--level``. The black viewer and the dark loading state stay below it. The app's
``holoscope.ui`` log lines are saved per trial. A dark photo never reaches the level: check which photo the log says
was opened.

Usage: python android/ci/gallery_ttfp.py OUT --trials 3 [--name PHOTO] [--busy] [--clear-cache] [--settle 1.0]
       [--level 40] [--timeout 40] [-s SERIAL]"""
import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from ux_audit import PKG, Adb, dump, first_grid_cell, parse_dump  # noqa: E402


def frame(adb: Adb) -> np.ndarray:
    raw = subprocess.run(adb.base + ["exec-out", "screencap"], capture_output=True, timeout=30).stdout
    w, h = np.frombuffer(raw[:8], "<u4")
    data = np.frombuffer(raw[len(raw) - w * h * 4:], np.uint8).reshape(h, w, 4)
    return data


def band_luma(img: np.ndarray) -> float:
    """Mean luma of two bands just above and below the centred loading text (rows 38-45 % and 55-62 %, the middle
    60 % of the width): inside a landscape photo fitted to the portrait width, clear of the text and the name label."""
    h, w = img.shape[:2]
    rows = list(range(int(0.38 * h), int(0.45 * h))) + list(range(int(0.55 * h), int(0.62 * h)))
    b = img[rows, int(0.2 * w):int(0.8 * w), :3].astype(float)
    return float((b @ np.array([0.299, 0.587, 0.114])).mean())


def find_cell(adb: Adb, out: Path, k: int, name: str | None) -> tuple[int, int, int, int] | None:
    """The grid cell showing ``name`` (cells carry the file name as content-desc), swiping up to 6 times to reach it;
    the first (newest) cell when no name is given."""
    for s in range(7):
        xml = dump(adb, out, f"t{k}-grid{s}", tries=10)
        nodes = parse_dump(xml)[0] if xml.startswith("<?xml") else []
        if name is None:
            return first_grid_cell(nodes)
        hit = [n.bounds for n in nodes if n.desc == name and n.cls.endswith("ImageView")]
        if hit:
            return hit[0]
        adb.sh("input swipe 540 1700 540 900 400")
        time.sleep(1.0)
    return None


def trial(adb: Adb, out: Path, k: int, settle: float, level: float, timeout: float, name: str | None,
          clear: bool, busy: bool) -> dict:
    adb.sh(f"am force-stop {PKG}")
    if clear:  # the app's own disk thumbnail cache (fix build); absent on main
        adb.sh(f"run-as {PKG} rm -rf cache/thumbs", check=False)
    time.sleep(1)
    adb.sh(f"am start -W -n {PKG}/.MainActivity")
    time.sleep(6)
    xml = dump(adb, out, f"t{k}-live", tries=10)
    nodes = parse_dump(xml)[0] if xml.startswith("<?xml") else []
    gal = [n for n in nodes if n.desc.startswith("Gallery")]
    if not gal:
        return {"error": "no Gallery button"}
    b = gal[0].bounds
    adb.sh(f"input tap {(b[0] + b[2]) // 2} {(b[1] + b[3]) // 2}")
    time.sleep(settle)
    cell = find_cell(adb, out, k, name)
    if not cell:
        return {"error": "no grid cell"}
    adb.sh("logcat -c", check=False)
    if busy:  # queue grid decodes as a user scrolling the grid would: fling down twice, back up three times, then tap
        for _ in range(2):
            adb.sh("input swipe 540 1800 540 500 120")
        for _ in range(3):
            adb.sh("input swipe 540 500 540 1800 120")
        time.sleep(0.3)
    t0 = time.monotonic()
    adb.sh(f"input tap {(cell[0] + cell[2]) // 2} {(cell[1] + cell[3]) // 2}")
    polls = []
    first = None
    while time.monotonic() - t0 < timeout:
        img = frame(adb)
        t = time.monotonic() - t0
        lum = band_luma(img)
        polls.append([round(t, 3), round(lum, 1)])
        if lum > level:
            first = t
            np.save(out / f"t{k}-first.npy", img[::4, ::4, :3])
            break
    log = adb.sh("logcat -d -v time -s holoscope.ui:I", check=False)
    (out / f"t{k}-log.txt").write_text(log, encoding="utf-8")
    adb.sh("input keyevent 4")
    time.sleep(1)
    adb.sh("input keyevent 4")
    time.sleep(1)
    return {"first_pixel_s": None if first is None else round(first, 3), "polls": polls,
            "poll_interval_s": round(float(np.diff([p[0] for p in polls]).mean()), 3) if len(polls) > 1 else None}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("out", type=Path)
    ap.add_argument("--trials", type=int, default=3)
    ap.add_argument("--settle", type=float, default=1.0)
    ap.add_argument("--level", type=float, default=40.0)
    ap.add_argument("--timeout", type=float, default=40.0)
    ap.add_argument("--name", help="open this photo (file name) instead of the newest")
    ap.add_argument("--busy", action="store_true", help="fling the grid down and back before the tap")
    ap.add_argument("--clear-cache", action="store_true", help="delete the app's disk thumbnail cache before each trial")
    ap.add_argument("-s", "--serial")
    a = ap.parse_args()
    a.out.mkdir(parents=True, exist_ok=True)
    adb = Adb(a.serial)
    n = adb.sh(f"ls /sdcard/Android/data/{PKG}/files", check=False).split()
    res = {"photos": sum(1 for x in n if x.startswith("photo_") and x.endswith((".png", ".jpg"))),
           "settle_s": a.settle, "level": a.level, "name": a.name, "clear_cache": a.clear_cache, "busy": a.busy, "trials": []}
    for k in range(a.trials):
        r = trial(adb, a.out, k, a.settle, a.level, a.timeout, a.name, a.clear_cache, a.busy)
        print(f"trial {k}: {r.get('first_pixel_s', r.get('error'))} s (poll ~{r.get('poll_interval_s')} s)", flush=True)
        res["trials"].append(r)
        (a.out / "ttfp.json").write_text(json.dumps(res, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
