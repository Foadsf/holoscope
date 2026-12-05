"""Judges for G-RAW-1..3 and G-HDR-1 (docs/GATES.md), with the methods fixed in docs/gates/CAPTURE.md.

Inputs are what the app writes for action raw_burst: report_<run>.json and the DNGs it names. G-RAW-2 needs LibRaw
(rawpy) on the PC; the other gates read the DNGs with holoscope.dng.

    python -m holoscope.gates.raw --dir DIR [--raw1 RUN] [--raw2 RUN ...] [--raw3 RUN] [--hdr RUN] [--out result.json]
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path
from typing import Any

import numpy as np

from .. import dng

CFA_NAMES = dng.CFA_NAMES
LIBRAW_FLIP = {1: 0, 3: 3, 6: 6, 8: 5}  # TIFF orientation -> LibRaw sizes.flip

# G-RAW-1's step bound (6/5 of the frame duration). The app's burst restart reads the same file (BuildConfig).
_BOUND = json.loads((Path(__file__).with_name("raw_step_bound.json")).read_text(encoding="utf-8"))
RAW_STEP_NUM, RAW_STEP_DEN, RAW_STEP_CAP_NS = int(_BOUND["num"]), int(_BOUND["den"]), int(_BOUND["cap_ns"])


def raw_step_limit_ns(min_frame_ns: int, exposure_ns: int = 0) -> int:
    """Largest step a burst keeps (CameraController.rawStepLimitNs computes the same, integer): num/den of the minimum
    frame duration capped at cap_ns (G-RAW-1); for an exposure longer than that, num/den of the exposure, uncapped."""
    m, e = int(min_frame_ns), int(exposure_ns)
    if m <= 0 and e <= 0:
        return 0
    if e > m:
        return e * RAW_STEP_NUM // RAW_STEP_DEN
    return min(m * RAW_STEP_NUM // RAW_STEP_DEN, RAW_STEP_CAP_NS)


XYZ_RGB = np.array([[0.412453, 0.357580, 0.180423], [0.212671, 0.715160, 0.072169], [0.019334, 0.119193, 0.950227]])


def libraw_rgb_cam(colour_matrix: tuple[float, ...]) -> np.ndarray:
    """LibRaw's camera -> sRGB matrix from a DNG ColorMatrix (XYZ -> camera), as its cam_xyz_coeff computes it."""
    cam_rgb = np.asarray(colour_matrix, dtype=np.float64).reshape(3, 3) @ XYZ_RGB
    cam_rgb /= cam_rgb.sum(axis=1, keepdims=True)
    return np.linalg.pinv(cam_rgb)


def load_report(d: Path, run: str) -> dict:
    return json.loads((d / f"report_{run}.json").read_text(encoding="utf-8"))


def _black_map(black: list[float], h: int, w: int) -> np.ndarray:
    return np.tile(np.asarray(black, dtype=np.float64).reshape(2, 2), (h // 2, w // 2))


def _linear(path: Path) -> tuple[np.ndarray, dict]:
    """DN above black of a DNG (merged DNGs: (sample - offset) / scale is done by the caller)."""
    tags, img = dng.read(path)
    return img.astype(np.float64), tags


def _roi(shape: tuple[int, int], frac: float = 0.5) -> tuple[slice, slice]:
    h, w = shape
    y0, x0 = int(h * (1 - frac) / 2) & ~1, int(w * (1 - frac) / 2) & ~1
    return slice(y0, h - y0), slice(x0, w - x0)


# ----------------------------------------------------------------------------- G-RAW-1

def g_raw_1(rep: dict, n_required: int = 8) -> dict[str, Any]:
    raw = rep.get("raw") or {}
    frames = raw.get("frames") or []
    min_fd = int(raw.get("min_frame_duration_ns") or 0)
    steps = [int(s) for s in raw.get("timestamp_steps_ns") or []]
    limit = raw_step_limit_ns(min_fd) if min_fd > 0 else RAW_STEP_CAP_NS
    exp_ok, iso_ok = [], []
    for f in frames:
        req, got = f["requested_exposure_ns"], f["exposure_ns"]
        exp_ok.append(abs(got - req) <= max(0.01 * req, 1))
        iso_ok.append(f["iso"] == f["requested_iso"])
    size_ok = bool(raw.get("size")) and raw["size"] == raw.get("full_size", raw["size"])
    res = {
        "frames": len(frames), "size": raw.get("size"), "min_frame_duration_ns": min_fd, "step_limit_ns": limit,
        "max_step_ns": max(steps) if steps else None, "steps_ns": steps,
        "exposure_matches": int(sum(exp_ok)), "iso_matches": int(sum(iso_ok)),
    }
    res["pass"] = bool(len(frames) >= n_required and steps and max(steps) <= limit and all(exp_ok) and all(iso_ok)
                       and size_ok and rep.get("status") == "ok")
    return res


# ----------------------------------------------------------------------------- G-RAW-2

def g_raw_2(d: Path, rep: dict) -> dict[str, Any]:
    import rawpy  # LibRaw: the truth for "opens in LibRaw"

    raw = rep["raw"]
    want_cfa = CFA_NAMES[int(raw["cfa"])]
    want_white = int(raw["white_level"])
    want_flip = LIBRAW_FLIP.get(int(raw["orientation"]), -1)
    out = []
    for f in raw["frames"]:
        name = f.get("dng")
        if not name:
            out.append({"index": f["index"], "pass": False, "why": "no DNG"})
            continue
        tags, _ = dng.read(d / name)
        r: dict[str, Any] = {"index": f["index"], "dng": name}
        try:
            with rawpy.imread(str(d / name)) as rp:
                cfa = "".join(chr(rp.color_desc[c]) for c in rp.raw_pattern.ravel())
                r["cfa"] = cfa.replace("G", "G")
                r["black_libraw"] = [float(b) for b in rp.black_level_per_channel]
                r["white_libraw"] = int(rp.white_level)
                r["flip_libraw"] = int(rp.sizes.flip)
                wb = list(rp.camera_whitebalance)[:3]
                neutral = tags.get(50728)
                # LibRaw's as-shot multipliers are proportional to 1 / AsShotNeutral
                mult = [1.0 / n for n in neutral] if neutral and all(neutral) else None
                r["wb_libraw"] = wb
                ratio_ok = bool(mult and wb[1] > 0 and all(
                    abs((wb[k] / wb[1]) / (mult[k] / mult[1]) - 1) < 0.01 for k in (0, 2)))
                # LibRaw turns the D65 ColorMatrix into camera -> sRGB (rows of cam->sRGB-primaries normalised to 1,
                # then inverted): rebuild that from the file's matrix and compare with what LibRaw computed
                cm = np.asarray(rp.color_matrix)[:, :3]
                d65 = 50721 if tags.get(50778, (0,))[0] == 21 else 50722
                want_cm = libraw_rgb_cam(tags[d65]) if d65 in tags else None
                cm_ok = want_cm is not None and np.allclose(cm, want_cm, atol=1e-3)
                r["colour_matrix_libraw"] = cm.round(4).tolist()
                r["colour_matrix_tag"] = d65
            # LibRaw keeps black levels as integers: compare with the report's (dynamic or static) black, rounded
            black_ok = all(abs(a - b) <= 0.5 for a, b in zip(sorted(r["black_libraw"]), sorted(f["black"])))
            r["checks"] = {"cfa": r["cfa"] == want_cfa, "black": black_ok, "white": r["white_libraw"] == want_white,
                           "as_shot_neutral": ratio_ok, "colour_matrix": bool(cm_ok),
                           "orientation": r["flip_libraw"] == want_flip}
            r["pass"] = all(r["checks"].values())
        except Exception as e:  # noqa: BLE001 - a file LibRaw cannot open fails the gate
            r["pass"] = False
            r["why"] = f"LibRaw: {e}"
        out.append(r)
    return {"files": out, "want": {"cfa": want_cfa, "white": want_white, "flip": want_flip},
            "pass": bool(out) and all(x["pass"] for x in out)}


# ----------------------------------------------------------------------------- G-RAW-3

def _frame_linear(d: Path, f: dict) -> np.ndarray:
    img, _ = _linear(d / f["dng"])
    return img - _black_map(f["black"], *img.shape)


def _merged_linear(d: Path, m: dict) -> np.ndarray:
    img, _ = _linear(d / m["dng"])
    return (img - m["offset"]) / m["scale"]


def _temporal_rms(a: np.ndarray, b: np.ndarray, mask: np.ndarray) -> float:
    """RMS(a - k b) / sqrt(2) over mask, k = mean(a) / mean(b) there (a brightness change between the two is not
    noise), the mean of the difference removed."""
    av, bv = a[mask], b[mask]
    k = av.mean() / bv.mean() if bv.mean() > 0 else 1.0
    dd = av - k * bv
    return float(np.sqrt(((dd - dd.mean()) ** 2).mean() / (1 + k * k)))


def g_raw_3(d: Path, rep: dict, n: int = 8, factor: float = 0.85) -> dict[str, Any]:
    frames = rep["raw"]["frames"]
    merges = rep.get("merge") or []
    if len(frames) < 2 * n or len(merges) < 2:
        return {"pass": False, "why": f"needs {2 * n} frames and two merges (groups 0-{n - 1},{n}-{2 * n - 1})"}
    white = rep["raw"]["white_level"]
    f0, f8 = _frame_linear(d, frames[0]), _frame_linear(d, frames[n])
    ma, mb = _merged_linear(d, merges[0]), _merged_linear(d, merges[1])
    ys, xs = _roi(f0.shape)
    mask = np.zeros(f0.shape, dtype=bool)
    mask[ys, xs] = True
    raw0, _ = _linear(d / frames[0]["dng"])
    raw8, _ = _linear(d / frames[n]["dng"])
    mask &= (raw0 < white - 2) & (raw8 < white - 2)
    signal = float(f0[mask].mean())
    s1 = _temporal_rms(f0, f8, mask)
    sm = _temporal_rms(ma, mb, mask)
    gain = s1 / sm if sm > 0 else math.inf
    spatial_1, spatial_m = float(f0[mask].std()), float(ma[mask].std())
    need = factor * math.sqrt(n)
    return {"n": n, "signal_dn": signal, "white_fraction": signal / white, "single_temporal_rms_dn": s1,
            "merged_temporal_rms_dn": sm, "snr_gain": gain, "required": need,
            "spatial_std_single_dn": spatial_1, "spatial_std_merged_dn": spatial_m,
            "spatial_gain_not_gated": spatial_1 / spatial_m if spatial_m > 0 else None,
            "pixels": int(mask.sum()), "focus_d": rep.get("params", {}).get("focus_d"),
            "pass": bool(gain >= need and 0.2 <= signal / white <= 0.6)}


# ----------------------------------------------------------------------------- G-HDR-1

def g_hdr_1(d: Path, rep: dict, required_stops: float = 3.0) -> dict[str, Any]:
    frames = rep["raw"]["frames"]
    merges = rep.get("merge") or []
    if len(merges) < 2:
        return {"pass": False, "why": "needs two bracket copies (--ei copies 2)"}
    white = rep["raw"]["white_level"]
    ga, gb = merges[0], merges[1]
    ma, mb = _merged_linear(d, ga), _merged_linear(d, gb)
    mid_a, mid_b = frames[ga["ref"]], frames[gb["ref"]]
    pa, pb = _frame_linear(d, mid_a), _frame_linear(d, mid_b)
    clip_mid = white - max(mid_a["black"])
    clip_merged = float(ga["clip_level"])

    def floor(a: np.ndarray, b: np.ndarray) -> float:
        mean = 0.5 * (a + b)
        thr = np.quantile(mean, 0.02)
        m = mean <= thr
        dd = a[m] - b[m]
        return float(np.sqrt(((dd - dd.mean()) ** 2).mean() / 2))

    nf_mid, nf_merged = floor(pa, pb), floor(ma, mb)
    dr_mid = math.log2(clip_mid / nf_mid) if nf_mid > 0 else math.inf
    dr_merged = math.log2(clip_merged / nf_merged) if nf_merged > 0 else math.inf
    # no clipped merged sample where an input was unclipped (copy A)
    raws = [_linear(d / frames[k]["dng"])[0] for k in ga["frames"]]
    any_unclipped = np.zeros(raws[0].shape, dtype=bool)
    for r in raws:
        any_unclipped |= r < white - 2
    gains = []
    ref = frames[ga["ref"]]
    for k in ga["frames"]:
        f = frames[k]
        gains.append(f["exposure_ns"] * f["iso"] / (ref["exposure_ns"] * ref["iso"]))
    short = frames[ga["frames"][int(np.argmin(gains))]]
    clip_px = (white - 2 - _black_map(short["black"], *ma.shape)) / min(gains)
    merged_clipped = ma >= clip_px - 1e-6
    bad = int((merged_clipped & any_unclipped).sum())
    gain_stops = dr_merged - dr_mid
    spread = math.log2(max(gains) / min(gains))
    return {"exposures_ns": [frames[k]["exposure_ns"] for k in ga["frames"]], "spread_stops": spread,
            "clip_middle_dn": clip_mid, "clip_merged_dn": clip_merged, "noise_floor_middle_dn": nf_mid,
            "noise_floor_merged_dn": nf_merged, "dr_middle_stops": dr_mid, "dr_merged_stops": dr_merged,
            "dr_gain_stops": gain_stops, "required_stops": required_stops,
            "middle_clipped_fraction": float((_linear(d / mid_a["dng"])[0] >= white - 2).mean()),
            "clipped_where_an_input_was_not": bad,
            "pass": bool(gain_stops >= required_stops and bad == 0)}


def g_time_4(reps: list[dict], capture_s: float = 0.5, result_s: float = 5.0) -> dict[str, Any]:
    """G-TIME-4: 8-frame full-size RAW bursts with DNGs. Capture = shutter (the burst request, RAW mode on) to the
    last frame received; result = shutter to every DNG and the merge saved. Every run must meet both."""
    runs = []
    for r in reps:
        t, raw = r.get("timings_ms", {}), r.get("raw", {})
        ok_shape = len(raw.get("frames", [])) == 8 and raw.get("size") == raw.get("full_size") \
            and r.get("params", {}).get("dng") is True
        cap, res = t.get("shutter_to_last_frame_ms"), t.get("shutter_to_saved_ms")
        runs.append({"run": r.get("run_id"), "capture_ms": cap, "result_ms": res, "configure_ms": t.get("configure_ms"),
                     "eight_full_dng": ok_shape,
                     "pass": bool(ok_shape and cap is not None and res is not None and 0 < cap <= capture_s * 1000
                                  and 0 < res <= result_s * 1000)})
    return {"runs": runs, "pass": bool(runs) and all(x["pass"] for x in runs)}


def _restart_side(r: dict, attempt: list[dict], reader_images: int, frame_ms: float) -> str:
    """'app' when the app held back the camera before this restart: the reader nearly exhausted (held images at the
    restart ≥ reader_images - 1) or a frame handler of the broken attempt longer than one frame duration; else
    'camera'. Fixed with G-RAW-4 (docs/gates/CAPTURE.md) before any reading."""
    held = int(r.get("held_images", 0))
    slow = max((float(f.get("handler_ms", 0)) for f in attempt), default=0.0)
    return "app" if held >= reader_images - 1 or slow > frame_ms else "camera"


def g_raw_4(reps: list[dict]) -> dict[str, Any]:
    """G-RAW-4: a uniform burst restarts exactly above G-RAW-1's step bound, and every restart is on record with what
    it needs to be explained (docs/gates/CAPTURE.md)."""
    runs = []
    for rep in reps:
        raw = rep.get("raw") or {}
        diag = raw.get("burst_diag") or {}
        frames = raw.get("frames") or []
        min_fd = int(raw.get("min_frame_duration_ns") or 0)
        lim = int(diag.get("step_limit_ns") or 0)
        g1_lim = g_raw_1(rep)["step_limit_ns"]
        req = int(frames[0]["requested_exposure_ns"]) if frames else 0
        want_lim = raw_step_limit_ns(min_fd, req)
        steps = [int(s) for s in raw.get("timestamp_steps_ns") or []]
        dframes, rlist = diag.get("frames") or [], diag.get("restarts") or []
        n_restarts = int(raw.get("restarts") or 0)
        last_attempt = [f for f in dframes if f.get("attempt") == n_restarts]
        need_r = ("why", "trigger_frame_number", "trigger_t_ns", "last_frame_number", "last_t_ns", "held_images")
        need_f = ("frame_number", "t_ns", "latency_ms", "handler_ms", "held_images")
        recorded = bool(diag) and all(all(k in r for k in need_r) for r in rlist) \
            and all(all(k in f for k in need_f) for f in dframes) and len(rlist) == n_restarts
        gaps_ok = all(int(r["trigger_t_ns"]) - int(r["last_t_ns"]) > lim
                      for r in rlist if str(r.get("why", "")).startswith("gap of") and recorded)
        frame_ms = (max(min_fd, req) / 1e6) if (min_fd or req) else 33.4
        reader = int(diag.get("reader_images") or 0)
        sides = [_restart_side(r, [f for f in dframes if f.get("attempt") == i], reader, frame_ms)
                 for i, r in enumerate(rlist)] if recorded else []
        res = {
            "run": rep.get("run_id"), "step_limit_ns": lim, "expected_limit_ns": want_lim, "g_raw_1_limit_ns": g1_lim,
            "max_step_ns": max(steps) if steps else None, "restarts": n_restarts, "recorded": recorded,
            "gap_restarts_above_limit": gaps_ok, "restart_side": sides, "held_peak": diag.get("held_peak"),
            "handler_ms_max": max((float(f["handler_ms"]) for f in dframes), default=None) if recorded else None,
            "final_frames_match": [f["frame_number"] for f in last_attempt] == [f["frame_number"] for f in frames],
        }
        res["pass"] = bool(rep.get("status") == "ok" and recorded and lim == want_lim and lim <= g1_lim
                           and steps and max(steps) <= lim and gaps_ok and res["final_frames_match"])
        runs.append(res)
    return {"runs": runs, "pass": bool(runs) and all(x["pass"] for x in runs)}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--dir", required=True, type=Path)
    ap.add_argument("--raw1")
    ap.add_argument("--raw2", nargs="*", default=[])
    ap.add_argument("--raw3")
    ap.add_argument("--hdr")
    ap.add_argument("--time4", nargs="*", default=[])
    ap.add_argument("--raw4", nargs="*", default=[])
    ap.add_argument("--out", type=Path)
    a = ap.parse_args(argv)
    res: dict[str, Any] = {}
    if a.raw1:
        res["G-RAW-1"] = g_raw_1(load_report(a.dir, a.raw1))
    if a.raw2:
        res["G-RAW-2"] = {r: g_raw_2(a.dir, load_report(a.dir, r)) for r in a.raw2}
        res["G-RAW-2"]["pass"] = all(v["pass"] for v in res["G-RAW-2"].values())
    if a.raw3:
        res["G-RAW-3"] = g_raw_3(a.dir, load_report(a.dir, a.raw3))
    if a.hdr:
        res["G-HDR-1"] = g_hdr_1(a.dir, load_report(a.dir, a.hdr))
    if a.time4:
        res["G-TIME-4"] = g_time_4([load_report(a.dir, r) for r in a.time4])
    if a.raw4:
        res["G-RAW-4"] = g_raw_4([load_report(a.dir, r) for r in a.raw4])
    txt = json.dumps(res, indent=1, default=float)
    if a.out:
        a.out.write_text(txt + "\n", encoding="utf-8")
    print(txt)
    return 0 if all(v.get("pass") for v in res.values() if isinstance(v, dict)) else 1


if __name__ == "__main__":
    sys.exit(main())
