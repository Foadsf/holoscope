"""Capture a focus stack on the phone with the app's `photo` intent, one manual-focus photo per slice, and pull it.

Until the app has a focus-stack mode this drives the existing intent: manual focus at each requested distance, fixed
exposure and ISO, AF and AE off. Each slice's focus distance is the one the capture result reported (the report's
`image.focus_diopters`), not the one requested. Run IDs are `<prefix>-NN`; only those files are pulled, and with
--clean only those files are deleted from the app's own folder afterwards.

    python python/tools/topo_stack.py --serial $SERIAL --prefix tdff1 --lo 7.0 --hi 10.0 --step 0.06 --out DIR

The phone lock (see the session rules) is the caller's job: create it before, delete it after.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import time
from pathlib import Path

APP = "io.github.foadsf.holoscope"
FILES = f"/sdcard/Android/data/{APP}/files"


def adb(serial: str, *args: str, check: bool = True, capture: bool = True) -> str:
    r = subprocess.run(["adb", "-s", serial, *args], capture_output=capture, text=True, timeout=120)
    if check and r.returncode != 0:
        raise RuntimeError(f"adb {' '.join(args)}: {r.stderr.strip()}")
    return r.stdout if capture else ""


def wait_report(serial: str, run_id: str, timeout_s: float) -> dict:
    t0 = time.time()
    while time.time() - t0 < timeout_s:
        out = adb(serial, "shell", f"cat {FILES}/report_{run_id}.json 2>/dev/null", check=False)
        if out.strip().startswith("{"):
            try:
                return json.loads(out)
            except json.JSONDecodeError:
                pass
        time.sleep(0.5)
    raise TimeoutError(f"no report for {run_id} after {timeout_s} s")


def lighting(out: Path, log: list[dict]) -> dict:
    """Luma mean and 99th percentile (8-bit DN) over the pulled slices: median, min and max over slices."""
    import cv2
    import numpy as np

    mean, p99, sat = [], [], []
    for e in log:
        img = cv2.imread(str(out / f"photo_{e['run_id']}.png"), cv2.IMREAD_COLOR)
        if img is None:
            continue
        y = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        mean.append(float(y.mean()))
        p99.append(float(np.percentile(y, 99)))
        sat.append(float((y >= 255).mean()))
    if not mean:
        return {}
    return {"luma_mean_dn": float(np.median(mean)), "luma_mean_range_dn": [min(mean), max(mean)],
            "luma_p99_dn": float(np.median(p99)), "luma_p99_max_dn": max(p99), "saturated_fraction_max": max(sat)}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--serial", required=True)
    ap.add_argument("--prefix", required=True)
    ap.add_argument("--lo", type=float, required=True, help="first focus distance, diopters")
    ap.add_argument("--hi", type=float, required=True, help="last focus distance, diopters")
    ap.add_argument("--step", type=float, default=0.06)
    ap.add_argument("--exposure-us", type=int, default=20000, help="a multiple of 10 ms under 50 Hz mains")
    ap.add_argument("--iso", type=int, default=160)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--clean", action="store_true", help="delete this run's files from the phone after pulling")
    ap.add_argument("--timeout", type=float, default=30.0)
    ap.add_argument("--torch", action="store_true", help="torch on during each photo")
    a = ap.parse_args()

    n = int(round((a.hi - a.lo) / a.step)) + 1
    focus = [round(a.lo + i * a.step, 4) for i in range(n)]
    a.out.mkdir(parents=True, exist_ok=True)
    log = []
    t_start = time.time()
    for i, d in enumerate(focus):
        run = f"{a.prefix}-{i:02d}"
        adb(a.serial, "shell", f"rm -f {FILES}/report_{run}.json", check=False)
        adb(a.serial, "shell", "am", "start", "-n", f"{APP}/.MainActivity", "--es", "action", "photo",
            "--es", "run_id", run, "--ef", "focus_d", str(d), "--ei", "exposure_us", str(a.exposure_us),
            "--ei", "iso", str(a.iso), "--ez", "torch", "true" if a.torch else "false")
        rep = wait_report(a.serial, run, a.timeout)
        img = rep.get("image", {})
        log.append({"run_id": run, "focus_d_requested": d, "focus_d_result": img.get("focus_diopters"),
                    "exposure_ns": img.get("exposure_ns"), "iso": img.get("iso"), "status": rep.get("status"),
                    "t_sensor_ns": img.get("t_sensor_ns")})
        print(f"{run} requested {d:.3f} D result {img.get('focus_diopters')} {rep.get('status')}", flush=True)
    t_capture = time.time() - t_start
    for e in log:
        run = e["run_id"]
        for name in (f"photo_{run}.png", f"report_{run}.json"):
            adb(a.serial, "pull", f"{FILES}/{name}", str(a.out / name))
        if a.clean:
            adb(a.serial, "shell", f"rm -f {FILES}/photo_{run}.png {FILES}/capture_{run}.mcap", check=False)
    (a.out / "stack.json").write_text(json.dumps({"prefix": a.prefix, "lo": a.lo, "hi": a.hi, "step": a.step,
                                                  "exposure_us": a.exposure_us, "iso": a.iso, "torch": a.torch,
                                                  "lighting": lighting(a.out, log),
                                                  "capture_s": t_capture, "slices": log}, indent=1))
    print(f"{n} slices in {t_capture:.0f} s -> {a.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
