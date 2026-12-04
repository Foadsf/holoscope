"""G-RAW and G-TIME-4 judge for the app's raw_burst runs (docs/GATES.md, docs/RAW.md).

    python -m holoscope.gates.raw DIR --runs R1 R2 ... [--snr RA RB] [--roi x0 y0 x1 y1] [--out result.json]

DIR holds each run's report_<run>.json and its DNGs, pulled from the phone. Per run:

- **G-RAW-1**: consecutive sensor timestamps step by at most 1.2 x the RAW stream's minimum frame duration (from the
  report), and every frame's capture result carries the requested exposure (within 0.1 %, the sensor's line-time
  quantisation) and exactly the requested sensitivity.
- **G-RAW-2**: every DNG opens in LibRaw (rawpy) with the CFA pattern, black level (the capture result's, scaled by the
  merge factor for the merged file), white level, AsShotNeutral and orientation of the report; the colour matrices are
  read back from the file's tags and compared with the report's, and LibRaw's camera -> sRGB matrix must be the one
  the D65 ColorMatrix gives.
- **G-TIME-4**: capture (shutter to last frame received) <= 0.5 s and result (shutter to saved files) <= 5 s.

``--snr RA RB`` decides **G-RAW-3** from two bursts of the same static scene with the same settings: the noise of one
frame is std(A0 - B0) / sqrt(2) and that of an N-frame merge std(MA - MB) / sqrt(2) (merges divided by 2^shift), per
CFA channel inside the ROI; temporal differences cancel the scene and fixed-pattern noise, so the ratio is the SNR gain
at equal signal. Pass: gain >= 0.85 sqrt(N) in every channel.
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path
from typing import Any

import numpy as np

from ..dngio import CFA_DNG, read_tags

INTERVAL_FACTOR = 1.2
EXPOSURE_TOL = 0.001
SNR_FACTOR = 0.85
CAPTURE_MS, RESULT_MS = 500.0, 5000.0
MERGE_SHIFT = 4


def judge_burst(rep: dict[str, Any]) -> dict[str, Any]:
    """G-RAW-1 for one report."""
    frames = rep.get("frames") or []
    min_ms = rep["raw"]["min_frame_duration_ns"] / 1e6
    limit = INTERVAL_FACTOR * min_ms
    iv = [f["interval_ms"] for f in frames[1:]]
    bad_settings = [i for i, f in enumerate(frames)
                    if abs(f["exposure_ns"] - f["exposure_ns_requested"]) > EXPOSURE_TOL * f["exposure_ns_requested"]
                    or f["iso"] != f["iso_requested"]]
    ok = len(frames) >= 2 and max(iv) <= limit and not bad_settings
    return {"frames": len(frames), "min_frame_duration_ms": min_ms, "limit_ms": limit,
            "interval_max_ms": max(iv) if iv else None, "interval_min_ms": min(iv) if iv else None,
            "frames_with_other_settings": bad_settings, "pass": bool(ok)}


def judge_timing(rep: dict[str, Any]) -> dict[str, Any]:
    t = rep.get("timings_ms", {})
    cap, res = t.get("capture_ms", math.inf), t.get("shutter_to_saved_ms", math.inf)
    return {"capture_ms": cap, "result_ms": res, "capture_limit_ms": CAPTURE_MS, "result_limit_ms": RESULT_MS,
            "pass": bool(cap <= CAPTURE_MS and res <= RESULT_MS)}


XYZ_RGB = np.array([[0.412453, 0.357580, 0.180423], [0.212671, 0.715160, 0.072169], [0.019334, 0.119193, 0.950227]])


def libraw_rgb_cam(color_matrix) -> np.ndarray:
    """LibRaw's cam_xyz_coeff: camera -> sRGB from an XYZ -> camera ColorMatrix (rows normalised to white)."""
    cam_rgb = np.array(color_matrix, dtype=float).reshape(3, 3) @ XYZ_RGB
    return np.linalg.pinv(cam_rgb / cam_rgb.sum(1, keepdims=True))


def _pattern(cfa: int) -> list[list[int]]:
    c = CFA_DNG[cfa]
    return [[c[0], c[1]], [c[2], c[3]]]


def judge_dng(path: Path, rep: dict[str, Any], frame: dict[str, Any] | None) -> dict[str, Any]:
    """G-RAW-2 for one DNG: frame is its report entry, None for the merged file (levels scaled by 2^shift)."""
    import rawpy

    raw = rep["raw"]
    scale = 1 if frame is not None else 2 ** MERGE_SHIFT
    first = frame if frame is not None else rep["frames"][0]
    black = [b * scale for b in first["black_level"]]
    neutral = first["as_shot_neutral"]
    checks: dict[str, bool] = {}
    tags = read_tags(path.read_bytes())
    with rawpy.imread(str(path)) as im:
        checks["opens"] = im.raw_image_visible.shape == (raw["height"], raw["width"])
        # LibRaw numbers colours 0 R, 1 G, 2 B, 3 second G
        pat = np.array(im.raw_pattern)
        checks["cfa"] = (np.where(pat == 3, 1, pat) == np.array(_pattern(raw["cfa"]))).all()
        checks["black_level"] = np.allclose(im.black_level_per_channel, np.round(black), atol=1)
        checks["white_level"] = im.white_level == raw["white_level"] * scale
        wb = np.array(im.camera_whitebalance[:3], dtype=float)
        checks["as_shot_neutral"] = np.allclose(wb / wb[1], [neutral[1] / n for n in neutral], rtol=1e-3)
        flip = {1: 0, 3: 3, 6: (5, 6), 8: (5, 6)}[raw["orientation"]]
        checks["orientation"] = tags[274][0] == raw["orientation"] and im.sizes.flip in np.atleast_1d(flip)
        mats = {"color_matrix1": tags.get(50721), "color_matrix2": tags.get(50722),
                "forward_matrix1": tags.get(50964), "forward_matrix2": tags.get(50965)}
        want = ["color_matrix1"] + (["color_matrix2"] if raw.get("illuminant2") else [])
        if raw.get("has_forward"):
            want += [k.replace("color", "forward") for k in want]
        # the file stores matrices as rationals over 10000: equal within half a step
        checks["color_matrices"] = all(mats[k] is not None and np.allclose(mats[k], raw[k], atol=6e-5) for k in want)
        # LibRaw's camera -> sRGB matrix must come from the file's D65 ColorMatrix (rawpy does not expose the DNG
        # matrices themselves): rgb_cam = pinv(rows-normalised(ColorMatrix . xyz_rgb)), as LibRaw computes it
        d65 = "color_matrix1" if raw.get("illuminant1") == 21 or not raw.get("illuminant2") else "color_matrix2"
        checks["libraw_uses_matrix"] = mats[d65] is not None and np.allclose(
            np.array(im.color_matrix)[:, :3], libraw_rgb_cam(mats[d65]), atol=2e-3)
        checks["black_level_tag"] = np.allclose(tags[50714], black, atol=1e-3)
    return {"file": path.name, "checks": {k: bool(v) for k, v in checks.items()}, "pass": all(checks.values())}


def _channels(img: np.ndarray, roi) -> list[np.ndarray]:
    x0, y0, x1, y1 = roi
    x0, y0 = x0 - x0 % 2, y0 - y0 % 2
    c = img[y0:y1, x0:x1].astype(np.float64)
    return [c[dy::2, dx::2] for dy in (0, 1) for dx in (0, 1)]


def snr_gain(single_a: np.ndarray, single_b: np.ndarray, merged_a: np.ndarray, merged_b: np.ndarray, n: int,
             roi, shift: int = MERGE_SHIFT) -> dict[str, Any]:
    """G-RAW-3 from two single frames and two n-frame merges of the same static scene."""
    s1 = _channels(single_a, roi)
    s2 = _channels(single_b, roi)
    m1 = _channels(merged_a / 2 ** shift, roi)
    m2 = _channels(merged_b / 2 ** shift, roi)
    rows = []
    for k in range(4):
        sigma1 = float(np.std(s1[k] - s2[k]) / math.sqrt(2))
        sigman = float(np.std(m1[k] - m2[k]) / math.sqrt(2))
        rows.append({"channel": k, "mean_dn": float((s1[k].mean() + s2[k].mean()) / 2), "noise_single_dn": sigma1,
                     "noise_merged_dn": sigman, "gain": sigma1 / sigman if sigman > 0 else math.inf})
    need = SNR_FACTOR * math.sqrt(n)
    gain = min(r["gain"] for r in rows)
    return {"n": n, "roi": list(roi), "channels": rows, "gain_min": gain, "threshold": need,
            "pass": bool(gain >= need)}


def main(argv: list[str] | None = None) -> int:
    import rawpy

    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("dir", type=Path)
    ap.add_argument("--runs", nargs="*", default=[])
    ap.add_argument("--snr", nargs=2, metavar=("RA", "RB"))
    ap.add_argument("--roi", nargs=4, type=int, default=[1008, 756, 3024, 2268], help="central half by default")
    ap.add_argument("--out", type=Path)
    a = ap.parse_args(argv)
    res: dict[str, Any] = {"schema": "holoscope.gate/1", "runs": {}}
    ok = True
    for run in a.runs:
        rep = json.loads((a.dir / f"report_{run}.json").read_text(encoding="utf-8"))
        r = {"status": rep["status"], "G-RAW-1": judge_burst(rep), "G-TIME-4": judge_timing(rep), "G-RAW-2": []}
        for i, f in enumerate(rep["frames"]):
            r["G-RAW-2"].append(judge_dng(a.dir / f["file"], rep, f))
        if "merged" in rep["files"]:
            r["G-RAW-2"].append(judge_dng(a.dir / rep["files"]["merged"], rep, None))
        r["pass"] = (rep["status"] == "ok" and r["G-RAW-1"]["pass"] and r["G-TIME-4"]["pass"]
                     and all(d["pass"] for d in r["G-RAW-2"]))
        ok &= r["pass"]
        res["runs"][run] = r
    if a.snr:
        reps = [json.loads((a.dir / f"report_{r}.json").read_text(encoding="utf-8")) for r in a.snr]

        def img(name):
            with rawpy.imread(str(a.dir / name)) as im:
                return im.raw_image_visible.copy()
        g = snr_gain(img(reps[0]["frames"][0]["file"]), img(reps[1]["frames"][0]["file"]),
                     img(reps[0]["files"]["merged"]), img(reps[1]["files"]["merged"]), len(reps[0]["frames"]), a.roi)
        g["runs"] = list(a.snr)
        res["G-RAW-3"] = g
        ok &= g["pass"]
    res["pass"] = bool(ok)
    text = json.dumps(res, indent=1)
    if a.out:
        a.out.write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
