"""G-TOPO-LED-1 on the phone: a lit and an unlit photo at the same fixed exposure and pose, the gloss map, and its
score against a hand-drawn mask (polygons of metal and of diffuse print/paper, in full-resolution pixels).

    python python/tools/topo_led.py capture --serial $SERIAL --prefix tled1 --out DIR [--exposure-us 10000 --iso 100]
    python python/tools/topo_led.py score DIR --mask mask.json --out EVIDENCE_DIR

mask.json: {"metal": [[[x, y], ...], ...], "diffuse": [[[x, y], ...], ...], "note": "..."}. OpenCV is used here
(a tool), never in the package. The phone lock is the caller's job.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from holoscope.topo import led  # noqa: E402
from topo_stack import APP, FILES, adb, wait_report  # noqa: E402


def capture(a: argparse.Namespace) -> int:
    a.out.mkdir(parents=True, exist_ok=True)
    log = []
    for torch in ("false", "true"):
        run = f"{a.prefix}-{'lit' if torch == 'true' else 'unlit'}"
        adb(a.serial, "shell", f"rm -f {FILES}/report_{run}.json", check=False)
        adb(a.serial, "shell", "am", "start", "-n", f"{APP}/.MainActivity", "--es", "action", "photo",
            "--es", "run_id", run, "--ef", "focus_d", str(a.focus_d), "--ei", "exposure_us", str(a.exposure_us),
            "--ei", "iso", str(a.iso), "--ez", "torch", torch)
        rep = wait_report(a.serial, run, 30.0)
        for name in (f"photo_{run}.png", f"report_{run}.json"):
            adb(a.serial, "pull", f"{FILES}/{name}", str(a.out / name))
        log.append({"run_id": run, "torch": torch, "image": rep.get("image"), "params": rep.get("params")})
        print(run, rep.get("status"), rep.get("image", {}).get("exposure_ns"), rep.get("params", {}).get("torch"))
    (a.out / "pair.json").write_text(json.dumps({"prefix": a.prefix, "runs": log}, indent=1))
    return 0


def poly_mask(shape: tuple[int, int], polys: list) -> np.ndarray:
    m = np.zeros(shape, np.uint8)
    for p in polys:
        cv2.fillPoly(m, [np.round(np.asarray(p, float)).astype(np.int32)], 1)
    return m.astype(bool)


def score(a: argparse.Namespace) -> int:
    pair = json.loads((a.dir / "pair.json").read_text())
    runs = {r["torch"]: r["run_id"] for r in pair["runs"]}
    lit = cv2.cvtColor(cv2.imread(str(a.dir / f"photo_{runs['true']}.png")), cv2.COLOR_BGR2GRAY)
    unlit = cv2.cvtColor(cv2.imread(str(a.dir / f"photo_{runs['false']}.png")), cv2.COLOR_BGR2GRAY)
    mask = json.loads(a.mask.read_text())
    metal = poly_mask(lit.shape, mask["metal"])
    diffuse = poly_mask(lit.shape, mask["diffuse"])
    g = led.gloss_map(lit, unlit, cell=a.cell)
    s = led.score_mask(g, metal, diffuse)
    if mask.get("card_unscored"):  # material not known in advance (paper or laminate): reported, never scored
        cu = poly_mask(lit.shape, mask["card_unscored"])
        cc = led._cells(cu.astype(np.float64), g.cell)[:g.glossy.shape[0], :g.glossy.shape[1]] >= 0.9
        s["card_unscored"] = {"cells": int(cc.sum()),
                              "glossy_fraction": float(g.glossy[cc].mean()) if cc.any() else None}
    a.out.mkdir(parents=True, exist_ok=True)
    vis = cv2.cvtColor(cv2.resize(lit, None, fx=0.25, fy=0.25, interpolation=cv2.INTER_AREA), cv2.COLOR_GRAY2BGR)
    gl = cv2.resize(g.glossy.astype(np.uint8) * 255, (vis.shape[1], vis.shape[0]), interpolation=cv2.INTER_NEAREST)
    vis[gl > 0] = (0.5 * vis[gl > 0] + np.array([0, 0, 127])).astype(np.uint8)
    for polys, col in ((mask["metal"], (0, 255, 255)), (mask["diffuse"], (255, 128, 0)),
                       (mask.get("card_unscored", []), (200, 0, 200))):
        for p in polys:
            cv2.polylines(vis, [np.round(np.asarray(p, float) / 4).astype(np.int32)], True, col, 2)
    cv2.imwrite(str(a.out / "gloss_overlay.jpg"), vis, [cv2.IMWRITE_JPEG_QUALITY, 85])
    np.save(a.out / "gloss_index.npy", g.index.astype(np.float32))
    repo = Path(__file__).resolve().parents[2]
    commit = subprocess.run(["git", "-C", str(repo), "rev-parse", "--short", "HEAD"], capture_output=True,
                            text=True).stdout.strip()
    res = {"gate": "G-TOPO-LED-1", "source": "phone", "device": "SM-N950F camera 0", "commit": commit,
           "threshold": 0.95, "value": s["accuracy"], "pass": s["pass"], "score": s, "cell_px": a.cell,
           "robust_sd_log_q": g.sd, "glossy_fraction": float(g.glossy.mean()),
           "truth": "hand-drawn mask (mask.json): metal = blade and steel ruler; diffuse = paper; card unscored",
           "saturated_fraction_lit": float((lit >= 250).mean()),
           "truth_uncertainty": "cells with < 90 % of one label are not scored"}
    (a.out / "result.json").write_text(json.dumps(res, indent=1) + "\n")
    print(json.dumps(res, indent=1))
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("capture")
    c.add_argument("--serial", required=True)
    c.add_argument("--prefix", required=True)
    c.add_argument("--out", type=Path, required=True)
    c.add_argument("--focus-d", type=float, default=8.7)
    c.add_argument("--exposure-us", type=int, default=10000)
    c.add_argument("--iso", type=int, default=100)
    s = sub.add_parser("score")
    s.add_argument("dir", type=Path)
    s.add_argument("--mask", type=Path, required=True)
    s.add_argument("--out", type=Path, required=True)
    s.add_argument("--cell", type=int, default=64)
    a = ap.parse_args()
    return capture(a) if a.cmd == "capture" else score(a)


if __name__ == "__main__":
    raise SystemExit(main())
