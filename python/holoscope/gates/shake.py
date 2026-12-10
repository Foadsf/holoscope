"""G-SHAKE judges (docs/gates/CAPTURE.md) on the phone's raw_burst and record outputs.

Images are the half-resolution grey of the RAW crop (mean of each 2 x 2 Bayer quad above black), so one image pixel
is two sensor pixels and a predicted blur in sensor pixels is halved on that grid. MTF50 and ESF widths are in that
grid. Frames are registered to the burst's first frame by integer translation (phase correlation); the ROIs are given
in the first frame's coordinates and cut from each frame at its shift.

    python -m holoscope.gates.shake --dir EVID --offset-runs r1 r2 r3 --lucky-run r4 --roi y0,y1,x0,x1 \\
        [--flat y0,y1,x0,x1] [--record-run r5] [--out result.json]
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

import numpy as np

from .. import dng, rawmerge as rm, shake
from .sfr import esfr, width_10_90

GRID = 0.5          # image pixels per sensor pixel
WIENER_NSR = 0.01   # G-SHAKE-6, fixed before the first run
DECONV_MIN_BLUR_PX = 1.5


# ----------------------------------------------------------------------------- images and registration

def half_grey(raw: np.ndarray, black: list[float] | tuple[float, ...]) -> np.ndarray:
    a = raw.astype(np.float64)
    h, w = a.shape[0] & ~1, a.shape[1] & ~1
    a = a[:h, :w] - np.tile(np.asarray(black, dtype=np.float64).reshape(2, 2), (h // 2, w // 2))
    return 0.25 * (a[0::2, 0::2] + a[0::2, 1::2] + a[1::2, 0::2] + a[1::2, 1::2])


def phase_shift(ref: np.ndarray, img: np.ndarray) -> tuple[int, int]:
    """Integer (dy, dx) with ref[y, x] ~ img[y - dy, x - dx] (phase correlation, Hann-windowed)."""
    h, w = ref.shape
    win = np.outer(np.hanning(h), np.hanning(w))
    a = np.fft.rfft2((ref - ref.mean()) * win)
    b = np.fft.rfft2((img - img.mean()) * win)
    r = a * np.conj(b)
    r /= np.maximum(np.abs(r), 1e-12)
    c = np.fft.irfft2(r, s=ref.shape)
    dy, dx = np.unravel_index(int(np.argmax(c)), c.shape)
    return (int(dy) - h if dy > h // 2 else int(dy), int(dx) - w if dx > w // 2 else int(dx))


def cut(img: np.ndarray, roi: tuple[int, int, int, int], shift: tuple[int, int] = (0, 0)) -> np.ndarray:
    """The ROI (first-frame coordinates) of a frame whose content sits at -shift from the first frame's."""
    y0, y1, x0, x1 = roi
    dy, dx = shift
    if y0 - dy < 0 or x0 - dx < 0 or y1 - dy > img.shape[0] or x1 - dx > img.shape[1]:
        raise ValueError("ROI leaves the frame at this shift")
    return img[y0 - dy:y1 - dy, x0 - dx:x1 - dx]


def parse_roi(s: str | None) -> tuple[int, int, int, int] | None:
    if not s:
        return None
    v = [int(x) for x in s.split(",")]
    if len(v) != 4 or v[1] <= v[0] or v[3] <= v[2]:
        raise ValueError("ROI is y0,y1,x0,x1")
    return v[0], v[1], v[2], v[3]


def edge_normal(res: dict[str, Any]) -> tuple[float, float]:
    """Unit normal (u along columns, v along rows) of the edge esfr() fitted."""
    s = math.tan(math.radians(res["angle_deg"]))
    n = (-s, 1.0) if res["transposed"] else (1.0, -s)
    m = math.hypot(*n)
    return n[0] / m, n[1] / m


def mtf_of(img: np.ndarray) -> dict[str, Any] | None:
    try:
        r = esfr(img)
    except ValueError:
        return None
    return r if math.isfinite(r["mtf50"]) else None


def overshoot(res: dict[str, Any]) -> float:
    """Largest excursion of the ESF beyond its two plateaus, as a fraction of the edge step."""
    e = np.asarray(res["esf"], dtype=np.float64)
    n = max(1, len(e) // 8)
    lo, hi = float(np.median(e[:n])), float(np.median(e[-n:]))
    if hi < lo:
        e, lo, hi = -e, -lo, -hi
    step = hi - lo
    return float(max(e.max() - hi, lo - e.min(), 0.0) / step) if step > 0 else math.inf


def flat_noise(img: np.ndarray) -> float:
    """Std of a region after removing its best-fit plane (shading is not noise)."""
    h, w = img.shape
    yy, xx = np.mgrid[0:h, 0:w]
    A = np.column_stack([np.ones(h * w), yy.ravel(), xx.ravel()])
    coef, *_ = np.linalg.lstsq(A, img.ravel(), rcond=None)
    return float((img.ravel() - A @ coef).std())


# ----------------------------------------------------------------------------- bursts

@dataclass
class Burst:
    run: str
    rep: dict
    frames: list[dict]
    raws: list[np.ndarray]
    images: list[np.ndarray]
    shifts: list[tuple[int, int]]
    timing: list[shake.FrameTiming]
    gyro: shake.Gyro | None
    f_px: float
    orientation: int
    crop: tuple[int, int, int, int]   # x, y, w, h in sensor pixels
    dir: Path


def _num(v) -> float:
    """A report number: null (the app writes NaN as null, issue #87) or absent is NaN."""
    return math.nan if v is None else float(v)


def load_burst(d: Path, run: str) -> Burst:
    rep = json.loads((d / f"report_{run}.json").read_text(encoding="utf-8"))
    raw = rep["raw"]
    frames = raw["frames"]
    full = raw.get("full_size") or raw["size"]
    crop = rep.get("params", {}).get("crop") or [0, 0, raw["size"][0], raw["size"][1]]
    raws, images = [], []
    for f in frames:
        _, px = dng.read(d / f["dng"])
        raws.append(px)
        images.append(half_grey(px, f["black"]))
    shifts = [(0, 0)] + [phase_shift(images[0], im) for im in images[1:]]
    timing = [shake.FrameTiming(int(f["t_ns"]), int(f["exposure_ns"]), int(f.get("skew_ns") or 0), int(full[1]),
                                int(crop[1]), int(crop[3])) for f in frames]
    gname = rep.get("files", {}).get("gyro")
    gyro = shake.Gyro.read_csv(d / gname) if gname and (d / gname).is_file() else None
    sm = rep.get("shake_model") or {}
    return Burst(run, rep, frames, raws, images, shifts, timing, gyro, _num(sm.get("focal_px")),
                 int(sm.get("sensor_orientation", 90)), (int(crop[0]), int(crop[1]), int(crop[2]), int(crop[3])), d)


def blur_at(bu: Burst, k: int, image_row: float, offset_ns: float) -> shake.Blur | None:
    """Predicted blur (sensor pixels) of frame k at an image row of the half-res grid (first-frame coordinates)."""
    if bu.gyro is None:
        return None
    ft = bu.timing[k]
    r = ft.row0 + (image_row - bu.shifts[k][0]) / GRID
    t0 = ft.t_ns + r / max(1, ft.rows_full - 1) * ft.skew_ns + offset_ns
    return shake.path(bu.gyro, int(round(t0)), int(round(t0 + ft.exposure_ns)), bu.f_px, bu.orientation)


def scaled(b: shake.Blur, s: float) -> shake.Blur:
    return replace(b, rms_px=b.rms_px * s, extent_px=b.extent_px * s, du=b.du * s, dv=b.dv * s, u=b.u * s, v=b.v * s)


def roi_mtf(bu: Burst, roi: tuple[int, int, int, int]) -> list[dict[str, Any] | None]:
    out = []
    for im, sh in zip(bu.images, bu.shifts):
        try:
            out.append(mtf_of(cut(im, roi, sh)))
        except ValueError:
            out.append(None)
    return out


# ----------------------------------------------------------------------------- pure judges

def offsets_judge(results: list[dict[str, Any]], frames: list[int], r_min: float = 0.6, spread_ms: float = 2.0,
                  bursts: int = 3, min_frames: int = 60) -> dict[str, Any]:
    ok_runs = [r for r, n in zip(results, frames) if "offset_ns" in r and n >= min_frames]
    offs = [r["offset_ns"] / 1e6 for r in ok_runs]
    rs = [r["r"] for r in ok_runs]
    spread = (max(offs) - min(offs)) if offs else math.inf
    passed = len(ok_runs) >= bursts and all(r >= r_min for r in rs) and spread <= spread_ms
    return {"offsets_ms": offs, "r": rs, "frames": frames, "spread_ms": spread,
            "offset_ns": float(np.median(offs) * 1e6) if offs else None, "pass": bool(passed)}


def lucky_judge(mtf50: list[float], picked: int, factor: float = 1.10, spread_min: float = 1.15) -> dict[str, Any]:
    m = np.array([x for x in mtf50 if math.isfinite(x)])
    if m.size < 0.9 * len(mtf50) or picked >= len(mtf50) or not math.isfinite(mtf50[picked]):
        return {"pass": False, "why": "MTF50 not measured on enough frames or on the picked frame"}
    med = float(np.median(m))
    p10, p90 = np.quantile(m, [0.1, 0.9])
    spread = float(p90 / p10) if p10 > 0 else math.inf
    ratio = mtf50[picked] / med
    exercised = spread >= spread_min
    return {"median_mtf50": med, "picked_mtf50": mtf50[picked], "ratio": ratio, "required": factor,
            "p90_over_p10": spread, "exercised": exercised, "best_possible_ratio": float(m.max() / med),
            "pass": bool(exercised and ratio >= factor)}


def kernel_fit(w: np.ndarray, b: np.ndarray) -> dict[str, Any]:
    """w^2 = w0^2 + c b^2 with w0^2, c >= 0; Pearson r between sqrt(w0^2 + c b^2) and w."""
    w, b = np.asarray(w, dtype=np.float64), np.asarray(b, dtype=np.float64)
    y, x = w * w, b * b
    A = np.column_stack([np.ones_like(x), x])
    (w02, c), *_ = np.linalg.lstsq(A, y, rcond=None)
    if c < 0:
        c, w02 = 0.0, float(y.mean())
    if w02 < 0:
        w02, c = 0.0, float((x * y).sum() / (x * x).sum())
    pred = np.sqrt(w02 + c * x)
    r = float(np.corrcoef(pred, w)[0, 1]) if pred.std() > 0 and w.std() > 0 else math.nan
    return {"w0_px": math.sqrt(w02), "c": float(c), "r": r, "n": int(w.size)}


def spearman(a: np.ndarray, b: np.ndarray) -> float:
    def rank(x: np.ndarray) -> np.ndarray:
        o = np.argsort(x, kind="stable")
        r = np.empty(len(x))
        r[o] = np.arange(len(x))
        for v in np.unique(x):          # ties share their mean rank
            k = x == v
            if k.sum() > 1:
                r[k] = r[k].mean()
        return r
    ra, rb = rank(np.asarray(a, dtype=np.float64)), rank(np.asarray(b, dtype=np.float64))
    return float(np.corrcoef(ra, rb)[0, 1]) if ra.std() > 0 and rb.std() > 0 else math.nan


# ----------------------------------------------------------------------------- gates on phone outputs

def g_shake_1(bursts: list[Burst], bands: int = 8) -> dict[str, Any]:
    res, n = [], []
    for bu in bursts:
        if bu.gyro is None or not math.isfinite(bu.f_px):
            res.append({"error": "no gyro samples or focal length in the report"})
        else:
            r = shake.estimate_offset(bu.images, bu.timing, bu.gyro, bu.f_px, bu.orientation, bands)
            r.pop("r_curve", None), r.pop("offsets_ms", None)
            res.append(r)
        n.append(len(bu.images))
    out = offsets_judge(res, n)
    out["runs"] = [bu.run for bu in bursts]
    out["detail"] = res
    out["excitation"] = [bu.rep.get("params", {}).get("excitation", "unrecorded") for bu in bursts]
    return out


def g_shake_2(bu: Burst, roi: tuple[int, int, int, int], offset_ns: float) -> dict[str, Any]:
    lucky = bu.rep.get("lucky")
    if not lucky or len(bu.frames) < 30:
        return {"pass": False, "why": "needs a 30-frame raw_burst with lucky > 0"}
    mt = roi_mtf(bu, roi)
    mtf50 = [r["mtf50"] if r else math.nan for r in mt]
    out = lucky_judge(mtf50, int(lucky["picked"]))
    row = 0.5 * (roi[0] + roi[1])
    host = [blur_at(bu, k, row, offset_ns) for k in range(len(bu.frames))]
    hb = [b.rms_px if b else math.inf for b in host]
    out.update({"run": bu.run, "picked": int(lucky["picked"]), "host_pick_at_measured_offset": int(np.argmin(hb)),
                "app_gyro_offset_ns": bu.rep.get("shake_model", {}).get("gyro_offset_ns"),
                "measured_offset_ns": offset_ns, "mtf50": mtf50, "predicted_blur_px": [None if not math.isfinite(x)
                                                                                     else x for x in hb]})
    return out


def _host_merge(bu: Burst, idx: list[int], nm: rm.NoiseModel) -> tuple[np.ndarray, str]:
    white = int(bu.rep["raw"]["white_level"])
    fr = [bu.frames[k] for k in idx]
    try:
        from .. import rawnative
        rawnative.lib()  # NativeUnavailable / import failure: the numpy port of the same merge
    except Exception:  # noqa: BLE001 - no native library: fall back to the numpy port
        frames = [rm.RawFrame(bu.raws[k], tuple(f["black"]), f["exposure_ns"] * 1e-9, f["iso"]) for k, f in zip(idx, fr)]
        out, _, _ = rm.merge_raw(frames, white, nm)
        return out, "python port"
    # the library loaded: a native merge error is a real failure of the phone's implementation and must surface,
    # not silently fall back to a different implementation
    h, w = bu.raws[0].shape
    with rawnative.Burst(w, h, white) as b:
        for k, f in zip(idx, fr):
            b.add(bu.raws[k], tuple(f["black"]), f["exposure_ns"] * 1e-9, f["iso"])
        out, _ = b.merge(list(range(len(idx))), 0, nm)
    return np.asarray(out, dtype=np.float64), "core"


def g_shake_3(bu: Burst, roi: tuple[int, int, int, int], flat: tuple[int, int, int, int] | None, k: int = 8,
              factor: float = 0.85) -> dict[str, Any]:
    lucky = bu.rep.get("lucky")
    merges = bu.rep.get("merge") or []
    if not lucky or len(bu.frames) < 2 * k:
        return {"pass": False, "why": f"needs a raw_burst with lucky {k} and at least {2 * k} frames"}
    group = [int(i) for i in lucky["group"]]
    m = next((x for x in merges if [int(i) for i in x["frames"]] == group and "dng" in x), None)
    if m is None:
        return {"pass": False, "why": "the lucky group's merged DNG is missing"}
    _, px = dng.read(bu.dir / m["dng"])
    merged = half_grey((px.astype(np.float64) - m["offset"]) / m["scale"], (0, 0, 0, 0))
    sh = phase_shift(bu.images[0], merged)
    try:
        mm = mtf_of(cut(merged, roi, sh))
    except ValueError:
        mm = None
    singles = [r["mtf50"] if r else math.nan for r in roi_mtf(bu, roi)]
    best = float(np.nanmax(singles)) if np.isfinite(singles).any() else math.nan
    out: dict[str, Any] = {"run": bu.run, "k": k, "group": group, "merged_mtf50": mm["mtf50"] if mm else None,
                           "best_single_mtf50": best, "best_single_frame": int(np.nanargmax(singles))
                           if math.isfinite(best) else None}
    sharp_ok = bool(mm is not None and mm["mtf50"] >= best)
    out["sharpness_pass"] = sharp_ok
    if flat is None:
        out.update({"noise": "unmeasured: no flat region given", "pass": False})
        return out
    order = sorted(range(len(bu.frames)), key=lambda i: (bu.frames[i].get("shake_px") is None,
                                                          bu.frames[i].get("shake_px") or 0.0))
    a_idx, b_idx = order[:k], order[k:2 * k]
    nmj = bu.rep.get("noise_model") or {}
    nm = rm.NoiseModel(nmj.get("shot_per_iso", 0.0), nmj.get("read_per_iso2", 0.0), nmj.get("read_floor", 1.0))
    ma, how = _host_merge(bu, a_idx, nm)
    mb, _ = _host_merge(bu, b_idx, nm)
    fy0, fy1, fx0, fx1 = (2 * v for v in flat)
    mask = np.zeros(ma.shape, dtype=bool)
    mask[fy0:fy1, fx0:fx1] = True
    white = bu.rep["raw"]["white_level"]
    s0, s1 = bu.raws[a_idx[0]].astype(np.float64), bu.raws[b_idx[0]].astype(np.float64)
    mask &= (s0 < white - 2) & (s1 < white - 2)
    from .raw import _temporal_rms, _black_map
    f0 = s0 - _black_map(bu.frames[a_idx[0]]["black"], *s0.shape)
    f1 = s1 - _black_map(bu.frames[b_idx[0]]["black"], *s1.shape)
    single = _temporal_rms(f0, f1, mask)
    merged_n = _temporal_rms(ma, mb, mask)
    need = 1.0 / (factor * math.sqrt(k))
    ratio = merged_n / single if single > 0 else math.inf
    out.update({"single_temporal_rms_dn": single, "merged_temporal_rms_dn": merged_n, "noise_ratio": ratio,
                "noise_required_max": need, "merge_code": how, "noise_pass": bool(ratio <= need),
                "signal_dn": float(f0[mask].mean()), "pixels": int(mask.sum())})
    out["pass"] = bool(sharp_ok and ratio <= need)
    return out


def g_shake_4(bu: Burst, roi: tuple[int, int, int, int], offset_ns: float, r_min: float = 0.8,
              c_range: tuple[float, float] = (0.5, 2.0)) -> dict[str, Any]:
    mt = roi_mtf(bu, roi)
    row = 0.5 * (roi[0] + roi[1])
    w, b = [], []
    for k, r in enumerate(mt):
        bl = blur_at(bu, k, row, offset_ns)
        if r is None or bl is None:
            continue
        w.append(width_10_90(r))
        b.append(shake.width_along(scaled(bl, GRID), edge_normal(r)))
    if len(w) < 10:
        return {"pass": False, "why": f"only {len(w)} frames with both an edge width and a gyro path"}
    fit = kernel_fit(np.array(w), np.array(b))
    fit.update({"run": bu.run, "measured_w_px": w, "predicted_b_px": b, "r_required": r_min, "c_range": c_range,
                "pass": bool(math.isfinite(fit["r"]) and fit["r"] >= r_min and c_range[0] <= fit["c"] <= c_range[1])})
    return fit


def g_shake_5(d: Path, run: str, offset_ns: float, rho_min: float = 0.9, coverage: float = 0.95,
              fps: float = 30.0) -> dict[str, Any]:
    from ..capture import read_capture
    rep = json.loads((d / f"report_{run}.json").read_text(encoding="utf-8"))
    files = rep.get("files", {})
    if "shake" not in files or "capture" not in files:
        return {"pass": False, "why": "the record run has no shake log or no capture"}
    log = np.loadtxt(d / files["shake"], delimiter=",", skiprows=1, ndmin=2)
    lt = np.loadtxt(d / files["shake"], delimiter=",", skiprows=1, usecols=0, dtype=np.int64, ndmin=1)
    live = dict(zip(lt.tolist(), log[:, 1].tolist()))
    cap = read_capture(d / files["capture"])
    gy = [e for e in cap.sensors if e.type == 4]
    if len(gy) < 10:
        return {"pass": False, "why": "no gyroscope events in the capture"}
    g = shake.Gyro(np.array([e.t_ns for e in gy], dtype=np.int64), np.array([e.v[:3] for e in gy], dtype=np.float64))
    o = np.argsort(g.t, kind="stable")
    g = shake.Gyro(g.t[o], g.w[o])
    p = rep.get("params", {})
    f_px, orient = float(p.get("focal_px") or math.nan), int(p.get("sensor_orientation") or 90)
    a, b, have = [], [], 0
    for fr in cap.frames:
        h = fr.header
        t0 = h.t_sensor_ns + h.rolling_shutter_skew_ns / 2 + offset_ns
        bl = shake.path(g, int(round(t0)), int(round(t0 + h.exposure_ns)), f_px, orient)
        if h.t_sensor_ns in live:
            have += 1
            if bl is not None and math.isfinite(live[h.t_sensor_ns]):
                a.append(live[h.t_sensor_ns])
                b.append(bl.rms_px)
    ts = np.sort(lt)
    step = float(np.median(np.diff(ts)) / 1e6) if ts.size > 1 else math.inf
    cov = have / max(1, len(cap.frames))
    rho = spearman(np.array(a), np.array(b)) if len(a) >= 10 else math.nan
    period_ms = 1000.0 / fps
    return {"run": run, "frames": len(cap.frames), "frames_with_live_value": have, "coverage": cov,
            "median_update_ms": step, "frame_period_ms": period_ms, "spearman": rho, "pairs": len(a),
            "app_gyro_offset_ns": p.get("gyro_offset_ns"), "measured_offset_ns": offset_ns,
            "pass": bool(math.isfinite(rho) and rho >= rho_min and cov >= coverage and step <= period_ms * 1.05)}


def g_shake_6(bu: Burst, roi: tuple[int, int, int, int], flat: tuple[int, int, int, int] | None, offset_ns: float,
              mtf_gain: float = 1.15, max_overshoot: float = 0.05, max_noise: float = 2.0, min_frames: int = 5
              ) -> dict[str, Any]:
    row = 0.5 * (roi[0] + roi[1])
    rows = []
    for k, (im, sh) in enumerate(zip(bu.images, bu.shifts)):
        bl = blur_at(bu, k, row, offset_ns)
        if bl is None or bl.rms_px < DECONV_MIN_BLUR_PX:
            continue
        kern = shake.kernel(scaled(bl, GRID))
        m = kern.shape[0] * 3
        y0, y1, x0, x1 = roi
        big = (y0 - m, y1 + m, x0 - m, x1 + m)
        if flat is not None:
            big = (min(big[0], flat[0] - m), max(big[1], flat[1] + m), min(big[2], flat[2] - m), max(big[3], flat[3] + m))
        big = (max(0, big[0]), min(im.shape[0], big[1]), max(0, big[2]), min(im.shape[1], big[3]))
        try:
            region = cut(im, big, sh)
        except ValueError:
            continue
        dec = shake.wiener(region, kern, WIENER_NSR)
        loc = (roi[0] - big[0], roi[1] - big[0], roi[2] - big[2], roi[3] - big[2])
        r0, r1 = mtf_of(cut(region, loc)), mtf_of(cut(dec, loc))
        if r0 is None or r1 is None:
            continue
        row_out = {"frame": k, "blur_px": bl.rms_px, "mtf50_in": r0["mtf50"], "mtf50_out": r1["mtf50"],
                   "gain": r1["mtf50"] / r0["mtf50"], "overshoot": overshoot(r1)}
        if flat is not None:
            fl = (flat[0] - big[0], flat[1] - big[0], flat[2] - big[2], flat[3] - big[2])
            n0, n1 = flat_noise(cut(region, fl)), flat_noise(cut(dec, fl))
            row_out["noise_ratio"] = n1 / n0 if n0 > 0 else math.inf
        rows.append(row_out)
    out: dict[str, Any] = {"run": bu.run, "frames": rows, "min_blur_px": DECONV_MIN_BLUR_PX, "nsr": WIENER_NSR}
    if len(rows) < min_frames:
        out.update({"pass": False, "exercised": False,
                    "why": f"{len(rows)} frames with predicted blur >= {DECONV_MIN_BLUR_PX} px (need {min_frames})"})
        return out
    gain = float(np.median([r["gain"] for r in rows]))
    over = float(np.median([r["overshoot"] for r in rows]))
    noise = float(np.median([r["noise_ratio"] for r in rows])) if flat is not None else math.nan
    out.update({"exercised": True, "median_gain": gain, "median_overshoot": over, "median_noise_ratio": noise,
                "pass": bool(gain >= mtf_gain and over <= max_overshoot and math.isfinite(noise) and noise <= max_noise)})
    if flat is None:
        out["why"] = "noise unmeasured: no flat region given"
    return out


# ----------------------------------------------------------------------------- CLI

def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--dir", required=True, type=Path)
    ap.add_argument("--offset-runs", nargs="*", default=[])
    ap.add_argument("--offset-ns", type=float, help="use this offset instead of measuring it (G-SHAKE-1 skipped)")
    ap.add_argument("--lucky-run")
    ap.add_argument("--record-run")
    ap.add_argument("--roi")
    ap.add_argument("--flat")
    ap.add_argument("--out", type=Path)
    a = ap.parse_args(argv)
    roi, flat = parse_roi(a.roi), parse_roi(a.flat)
    res: dict[str, Any] = {"grid": "half-resolution quad mean of the RAW crop; blur in that grid = sensor px / 2"}
    offset = a.offset_ns
    if a.offset_runs:
        bursts = [load_burst(a.dir, r) for r in a.offset_runs]
        res["G-SHAKE-1"] = g_shake_1(bursts)
        offset = res["G-SHAKE-1"]["offset_ns"] if offset is None else offset
    if offset is None and (a.lucky_run or a.record_run):
        print("an offset is needed: --offset-runs or --offset-ns", file=sys.stderr)
        return 2
    if a.lucky_run and roi:
        bu = load_burst(a.dir, a.lucky_run)
        res["G-SHAKE-2"] = g_shake_2(bu, roi, offset)
        res["G-SHAKE-3"] = g_shake_3(bu, roi, flat)
        res["G-SHAKE-4"] = g_shake_4(bu, roi, offset)
        res["G-SHAKE-6"] = g_shake_6(bu, roi, flat, offset)
    if a.record_run:
        res["G-SHAKE-5"] = g_shake_5(a.dir, a.record_run, offset)
    txt = json.dumps(res, indent=1, default=float)
    if a.out:
        a.out.write_text(txt + "\n", encoding="utf-8")
    print(txt)
    return 0 if all(v.get("pass") for v in res.values() if isinstance(v, dict)) else 1


if __name__ == "__main__":
    sys.exit(main())
