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


def raw_mean(d: Path, run: str) -> tuple[np.ndarray, float, int]:
    """Mean of a raw_burst's DNG frames (raw_<run>_NN.dng) in linear DN above black, each 2 x 2 CFA quad averaged and
    repeated back to full resolution (so polygons and cells keep full-resolution pixel units). Returns the image, the
    white level above black and the number of frames. rawpy is needed only here."""
    import rawpy
    files = sorted(d.glob(f"raw_{run}_*.dng"))
    if not files:
        raise SystemExit(f"no raw_{run}_*.dng in {d}")
    acc, white = None, 0.0
    for f in files:
        with rawpy.imread(str(f)) as r:
            a = r.raw_image_visible.astype(np.float64)
            blk = np.asarray(r.black_level_per_channel, np.float64)
            a -= blk[r.raw_colors_visible]
            white = float(r.white_level) - float(blk.max())
        acc = a if acc is None else acc + a
    m = acc / len(files)
    h, w = (m.shape[0] // 2) * 2, (m.shape[1] // 2) * 2
    q = m[:h, :w].reshape(h // 2, 2, w // 2, 2).mean(axis=(1, 3))
    return np.repeat(np.repeat(q, 2, 0), 2, 1), white, len(files)


def view8(img: np.ndarray, white: float | None) -> np.ndarray:
    """8-bit picture of a frame for overlays: as is for 8-bit photos, gamma 2.2 of the linear range for RAW."""
    if white is None:
        return img
    return np.clip(255.0 * np.clip(img / white, 0, 1) ** (1 / 2.2), 0, 255).astype(np.uint8)


def preview(a: argparse.Namespace) -> int:
    """Quarter-resolution picture of the unlit frame (for drawing the mask before any lit frame is opened), with the
    mask drawn on it when one is given."""
    img, white, n = raw_mean(a.dir, a.unlit)
    vis = cv2.cvtColor(cv2.resize(view8(img, white), None, fx=0.25, fy=0.25, interpolation=cv2.INTER_AREA),
                       cv2.COLOR_GRAY2BGR)
    if a.mask:
        mask = json.loads(a.mask.read_text())
        for polys, col in ((mask["metal"], (0, 255, 255)), (mask["diffuse"], (255, 128, 0)),
                           (mask.get("card_unscored", []), (200, 0, 200))):
            for p in polys:
                cv2.polylines(vis, [np.round(np.asarray(p, float) / 4).astype(np.int32)], True, col, 2)
    if a.grid:
        for x in range(0, vis.shape[1], 50):
            cv2.line(vis, (x, 0), (x, vis.shape[0] - 1), (0, 200, 0) if x % 250 else (0, 0, 255), 1)
        for y in range(0, vis.shape[0], 50):
            cv2.line(vis, (0, y), (vis.shape[1] - 1, y), (0, 200, 0) if y % 250 else (0, 0, 255), 1)
    cv2.imwrite(str(a.out), vis, [cv2.IMWRITE_JPEG_QUALITY, 90])
    print(f"{a.out}: {n} frames, white {white:.0f} DN, median {np.median(img):.1f} DN")
    return 0


def score(a: argparse.Namespace) -> int:
    white = None
    if a.raw:  # linear RAW bursts: DN above black, the saturation guard just under the white level
        lit, white, n_lit = raw_mean(a.dir, a.lit)
        unlit, _, n_unlit = raw_mean(a.dir, a.unlit)
        sat_level, min_unlit = white - 8.0, 8.0
    else:
        pair = json.loads((a.dir / "pair.json").read_text())
        runs = {r["torch"]: r["run_id"] for r in pair["runs"]}
        lit = cv2.cvtColor(cv2.imread(str(a.dir / f"photo_{runs['true']}.png")), cv2.COLOR_BGR2GRAY)
        unlit = cv2.cvtColor(cv2.imread(str(a.dir / f"photo_{runs['false']}.png")), cv2.COLOR_BGR2GRAY)
        sat_level, min_unlit = 250, 8.0
    mask = json.loads(a.mask.read_text())
    metal = poly_mask(lit.shape, mask["metal"])
    diffuse = poly_mask(lit.shape, mask["diffuse"])
    g = led.gloss_map(lit, unlit, cell=a.cell, sat_level=sat_level, min_unlit=min_unlit)
    s = led.score_mask(g, metal, diffuse)
    if mask.get("card_unscored"):  # material not known in advance (paper or laminate): reported, never scored
        cu = poly_mask(lit.shape, mask["card_unscored"])
        cc = led._cells(cu.astype(np.float64), g.cell)[:g.glossy.shape[0], :g.glossy.shape[1]] >= 0.9
        s["card_unscored"] = {"cells": int(cc.sum()),
                              "glossy_fraction": float(g.glossy[cc].mean()) if cc.any() else None}
    a.out.mkdir(parents=True, exist_ok=True)
    vis = cv2.cvtColor(cv2.resize(view8(lit, white), None, fx=0.25, fy=0.25, interpolation=cv2.INTER_AREA), cv2.COLOR_GRAY2BGR)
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
           "saturated_fraction_lit": float((lit >= sat_level).mean()),
           "input": ({"raw": True, "frames": [n_lit, n_unlit], "units": "DN above black, 2 x 2 CFA mean",
                     "white_dn": white, "sat_level_dn": sat_level, "min_unlit_dn": min_unlit}
                     if a.raw else {"raw": False, "sat_level": sat_level, "min_unlit": min_unlit}),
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
    s.add_argument("--raw", action="store_true", help="score raw_burst DNGs (with --lit and --unlit run ids)")
    s.add_argument("--lit", default="")
    s.add_argument("--unlit", default="")
    p = sub.add_parser("preview")
    p.add_argument("dir", type=Path)
    p.add_argument("--unlit", required=True, help="raw_burst run id of the unlit frames")
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--mask", type=Path)
    p.add_argument("--grid", action="store_true", help="lines every 200 full-resolution px (red every 1000)")
    a = ap.parse_args()
    return {"capture": capture, "score": score, "preview": preview}[a.cmd](a)


if __name__ == "__main__":
    raise SystemExit(main())
