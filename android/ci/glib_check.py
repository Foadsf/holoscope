#!/usr/bin/env python3
"""G-LIB-1 on an emulator (issue #128): how long the gallery takes to open with the app's folder as it is, then with
200 saved items. An item is a shutter photo (``photo_YYYYMMDD-HHMMSS.png``, 320 x 240) and its report
(``report_<run>.json``, about 3 kB, source "user"), as the gallery reads them when it opens. The time is the
platform's own launch measure: ActivityTaskManager's ``Displayed .../.ui.GalleryActivity ... +XmsYms``, from the tap
on the gallery button to the gallery's first frame.

    python3 android/ci/glib_check.py OUT_DIR PKG [--trials 3]

A measurement, not a gate verdict (G-LIB-1 is judged on a phone): it prints the medians and always exits 0, except
for "not measured" (exit 3) when no launch time is found. Deletes exactly the files it pushed.
"""
from __future__ import annotations

import argparse
import json
import re
import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from zoom_check import adb, hierarchy, png, tap_centre  # noqa: E402

DISPLAYED = re.compile(r"Displayed \S+/\.ui\.GalleryActivity[^+]*\+(?:(\d+)s)?(\d+)ms")


def seed(out: Path, n: int) -> list[str]:
    d = out / "seed"
    d.mkdir(parents=True, exist_ok=True)
    pic = out / "seed_pic.png"
    png(pic, 320, 240)
    data = pic.read_bytes()
    names = []
    t0 = time.mktime((2026, 1, 1, 0, 0, 0, 0, 0, -1))
    for k in range(n):
        run = time.strftime("%Y%m%d-%H%M%S", time.localtime(t0 + 61 * k))
        photo, rep = f"photo_{run}.png", f"report_{run}.json"
        (d / photo).write_bytes(data)
        report = {"schema": "holoscope.report/1", "run_id": run, "action": "photo", "status": "ok",
                  "source": "user", "app_version": "0.1.0", "files": {"png": photo}, "warnings": [],
                  "params": {"focus_d": 2.73, "exposure_us": 10000, "iso": 100, "torch": False, "zoom": 1},
                  "camera": {"id": "0", "photo": "4032x3024", "notes": ["padding to a phone-sized report"] * 60}}
        (d / rep).write_text(json.dumps(report), encoding="utf-8")
        names += [photo, rep]
    return names


def trial(out: Path, pkg: str, key: str) -> int | None:
    adb("shell", f"am force-stop {pkg}")
    adb("shell", f"am start -W -n {pkg}/.MainActivity", timeout=90)
    time.sleep(6)
    live = hierarchy(out, key, pkg)
    sh = [b for c, b in live if c == "ShutterButton"]
    gal = [b for c, b in live if c == "ImageView" and sh and b[2] <= sh[0][0] and b[1] < sh[0][3] and b[3] > sh[0][1]]
    if not gal:
        return None
    adb("logcat", "-c")
    tap_centre(gal[0])
    time.sleep(6)
    log = adb("logcat", "-d", "-s", "ActivityTaskManager:I", "ActivityManager:I")
    (out / f"{key}_log.txt").write_text(log, encoding="utf-8")
    adb("shell", "input keyevent 4")
    time.sleep(1)
    m = DISPLAYED.search(log)
    return None if not m else int(m.group(1) or 0) * 1000 + int(m.group(2))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("out", type=Path)
    ap.add_argument("pkg")
    ap.add_argument("--trials", type=int, default=3)
    a = ap.parse_args()
    a.out.mkdir(parents=True, exist_ok=True)
    files = f"/sdcard/Android/data/{a.pkg}/files"
    res: dict = {"items_before": len(adb("shell", f"ls {files}").split())}
    res["as_is_ms"] = [trial(a.out, a.pkg, f"asis{k}") for k in range(a.trials)]
    names = seed(a.out, 200)
    adb("push", str(a.out / "seed") + "/.", files + "/", timeout=300)
    try:
        res["items_seeded"] = len(names) // 2
        res["with_200_ms"] = [trial(a.out, a.pkg, f"n200_{k}") for k in range(a.trials)]
    finally:
        for k in range(0, len(names), 40):
            adb("shell", "cd " + files + " && rm -f " + " ".join(names[k:k + 40]))
        res["items_after"] = len(adb("shell", f"ls {files}").split())
    for k in ("as_is_ms", "with_200_ms"):
        v = [x for x in res[k] if x is not None]
        res[k.replace("_ms", "_median_ms")] = statistics.median(v) if v else None
    (a.out / "glib_check.json").write_text(json.dumps(res, indent=1) + "\n", encoding="utf-8")
    print(f"G-LIB-1 emulator (a measurement, not a verdict): gallery open median {res['as_is_median_ms']} ms as is "
          f"({res['items_before']} files), {res['with_200_median_ms']} ms with 200 items; trials {res['as_is_ms']} / "
          f"{res['with_200_ms']}; files after cleanup {res['items_after']}")
    if res["with_200_median_ms"] is None:
        print("G-LIB-1 emulator: not measured: no launch time in the log")
        return 3
    return 0


if __name__ == "__main__":
    sys.exit(main())
