"""The rear LED as a light source: analysis of lit/unlit interleaved captures (action led_interleave).

Ported from holoscan-core (https://github.com/Foadsf/holoscan-core, PR #18, python/holoscan_core/flash.py,
Apache-2.0) to holoscope's capture format: header bit 0 (FLAG_TORCH) is the capture result's FLASH_MODE, bit 5
(FLAG_LIT_REQUESTED) the frame's own request. Everything works on the luma plane, which is linear in scene radiance
only with ``tonemap=linear``.

Twin of FlashPlan.java: request_flash_mode, frame_flags, PERIOD_* .
"""
from __future__ import annotations

import math
from typing import Any

import numpy as np

from .capture import FLAG_FLASH_FIRED, FLAG_LIT_REQUESTED, FLAG_TORCH, Capture

MAINS_HZ = 50.0
MIN_PERIOD, MAX_PERIOD, DEFAULT_PERIOD = 3, 8, 4
FLASH_MODE_OFF, FLASH_MODE_TORCH = 0, 2


def period(requested: int) -> int:
    return min(max(requested, MIN_PERIOD), MAX_PERIOD)


def request_flash_mode(k: int) -> int:
    return FLASH_MODE_TORCH if k == 0 else FLASH_MODE_OFF


def frame_flags(flags: int, result_flash_mode: int | None) -> int:
    return flags | FLAG_TORCH if result_flash_mode == FLASH_MODE_TORCH else flags & ~FLAG_TORCH


def images(cap: Capture) -> list[np.ndarray]:
    imgs = [f.image() for f in cap.frames]
    if len({im.shape for im in imgs}) > 1:
        raise ValueError("frames have different shapes")
    return imgs


def lit_mask(cap: Capture) -> np.ndarray:
    """What the HAL reported (result FLASH_MODE)."""
    return np.array([bool(f.header.flags & FLAG_TORCH) for f in cap.frames])


def requested_mask(cap: Capture) -> np.ndarray:
    return np.array([bool(f.header.flags & FLAG_LIT_REQUESTED) for f in cap.frames])


def two_level_split(x: np.ndarray) -> tuple[float, np.ndarray]:
    """Otsu threshold of a 1-D sample and the bright mask."""
    s = np.sort(np.asarray(x, dtype=np.float64))
    if s.size == 0:
        raise ValueError("two_level_split needs a non-empty sample")
    best, thr = -1.0, float(s[0])
    for k in range(1, len(s)):
        a, b = s[:k], s[k:]
        between = len(a) * len(b) * (a.mean() - b.mean()) ** 2
        if between > best:
            best, thr = between, 0.5 * (s[k - 1] + s[k])
    return thr, np.asarray(x) > thr


def flash_pairs(lit: np.ndarray) -> list[tuple[int, int, int]]:
    """(lit, clean unlit before, clean unlit after): the nearest frame on each side that is neither lit nor right
    after a lit one, at most period frames away."""
    out = []
    n = len(lit)

    def clean(j: int) -> bool:
        return not lit[j] and (j == 0 or not lit[j - 1])

    for i in np.flatnonzero(lit):
        # at most MAX_PERIOD frames away on either side: the backward range must reach i - MAX_PERIOD, as the
        # forward one reaches i + MAX_PERIOD (the old stop reached only i - MAX_PERIOD + 1)
        a = next((j for j in range(i - 1, max(-1, i - MAX_PERIOD - 1), -1) if clean(j)), None)
        b = next((j for j in range(i + 2, min(n, i + MAX_PERIOD + 1)) if clean(j)), None)
        if a is not None and b is not None:
            out.append((int(i), a, b))
    return out


def flash_only(cap: Capture, imgs: list[np.ndarray], i: int, a: int, b: int) -> np.ndarray:
    """Frame i minus the time-interpolated ambient of frames a and b (still phone: no warping), float."""
    ta, tb, ti = (cap.frames[k].header.t_sensor_ns for k in (a, b, i))
    w = (ti - ta) / (tb - ta) if tb != ta else 0.5
    return imgs[i].astype(np.float64) - ((1 - w) * imgs[a].astype(np.float64) + w * imgs[b].astype(np.float64))


def central_roi(shape: tuple[int, int], frac: float) -> tuple[slice, slice]:
    h, w = shape
    dh, dw = max(1, int(h * frac / 2)), max(1, int(w * frac / 2))
    return slice(h // 2 - dh, h // 2 + dh), slice(w // 2 - dw, w // 2 + dw)


def alternation(cap: Capture) -> dict[str, Any]:
    """Per frame: requested (bit 5), reported (bit 0), fired, and bright by a two-level split of the mean luma; the
    frame right after a requested-lit one is judged on its lower half (the LED switches mid-readout and still lights
    that frame's top rows)."""
    imgs = images(cap)
    req, rep = requested_mask(cap), lit_mask(cap)
    fired = np.array([bool(f.header.flags & FLAG_FLASH_FIRED) for f in cap.frames])
    metric = np.empty(len(imgs))
    for k, im in enumerate(imgs):
        after_lit = k > 0 and req[k - 1]
        metric[k] = im[im.shape[0] // 2:].mean() if after_lit else im.mean()
    thr, bright = two_level_split(metric)
    agree = (bright == req) & (rep == req)
    lit_idx = np.flatnonzero(req)
    gaps = np.diff(lit_idx) if len(lit_idx) > 1 else np.array([])
    return {"frames": len(imgs), "requested_lit": int(req.sum()), "reported_lit": int(rep.sum()),
            "fired": int(fired.sum()), "bright": int(bright.sum()), "threshold_luma": round(float(thr), 3),
            "bright_vs_request_disagree": int((bright != req).sum()),
            "result_vs_request_disagree": int((rep != req).sum()),
            "agree": int(agree.sum()), "agree_fraction": float(agree.mean()) if len(agree) else 0.0,
            "lit_mean_luma": float(metric[req].mean()) if req.any() else None,
            "unlit_mean_luma": float(metric[~req].mean()) if (~req).any() else None,
            "lit_gaps": sorted(set(int(g) for g in gaps)),
            "first_frames": "".join("L" if v else "u" for v in req[:24])}


def ambient_residual(cap: Capture, roi: float = 0.8, led_frac: float = 0.02, q: float = 0.9) -> dict[str, Any]:
    """G-LED-2: residual ambient in lit-minus-unlit images (docs/gates/CAPTURE.md).

    Each lit frame gives one LED-only image (lit - time-interpolated clean neighbours). Regions come from their mean:
    LED-lit = its top quartile within the central ROI; unlit = below led_frac of its 99th percentile. Per image, the
    residual is |its mean in the unlit region| over its mean in the LED-lit region. With fewer than 1 % unlit pixels
    the null method is used: each clean unlit frame takes a lit frame's place, and its residual is |its mean in the
    LED-lit region| over the mean LED-only signal there. The gate value is the q quantile over images (q = 0.9)."""
    imgs = images(cap)
    req = requested_mask(cap)
    pairs = flash_pairs(req)
    if not pairs:
        return {"error": "no lit frame with clean unlit neighbours on both sides"}
    ys, xs = central_roi(imgs[0].shape, roi)
    fos = [flash_only(cap, imgs, *p)[ys, xs] for p in pairs]
    mean_fo = np.mean(fos, axis=0)
    p99 = float(np.quantile(mean_fo, 0.99))
    lit_region = mean_fo >= np.quantile(mean_fo, 0.75)
    led_mean = float(mean_fo[lit_region].mean())
    unlit_region = mean_fo < led_frac * p99
    res: dict[str, Any] = {"pairs": len(pairs), "led_only_mean_lit_region": led_mean, "led_only_p99": p99,
                           "unlit_region_fraction": float(unlit_region.mean()), "quantile": q}
    if led_mean <= 0:
        return {**res, "error": "no LED signal"}
    if unlit_region.mean() >= 0.01:
        res["method"] = "unlit_region"
        lit = [float(f[lit_region].mean()) for f in fos]
        if min(lit) <= 0:  # an LED-only image with no LED signal has no residual ratio (#103)
            return {**res, "error": f"no LED signal in the lit region of {sum(x <= 0 for x in lit)} LED-only image(s)"}
        per = [abs(float(f[unlit_region].mean())) / x for f, x in zip(fos, lit)]
    else:
        clean = [k for k in range(1, len(req)) if not req[k] and not req[k - 1]]
        cs = set(clean)
        per = []
        for k in clean:
            a = next((j for j in range(k - 1, 0, -1) if j in cs), None)
            b = next((j for j in range(k + 1, len(req)) if j in cs), None)
            if a is not None and b is not None and b - a <= 2 * MAX_PERIOD:
                per.append(abs(float(flash_only(cap, imgs, k, a, b)[ys, xs][lit_region].mean())) / led_mean)
        if not per:
            return {**res, "error": "no clean unlit frame with clean neighbours for the null method"}
        res["method"] = "null_frames"
    res["images"] = len(per)
    res["residual_median"] = float(np.median(per))
    res["residual_max"] = float(np.max(per))
    res["residual"] = float(np.quantile(per, q))
    return res


def ambient_removal_null(cap: Capture, roi: float = 0.8, q: float = 0.9) -> dict[str, Any]:
    """G-LED-2b: the subtraction's error where its correct result is known (docs/gates/CAPTURE.md).

    Each clean unlit frame with clean unlit neighbours takes a lit frame's place in the same subtraction (frame -
    time-interpolated neighbours), whose correct result is zero. Region: G-LED-2's LED-lit region (top quartile of
    the mean LED-only image within the central ROI). Per frame, the residual is |its subtracted mean in the region|
    over the LED-only mean there, and the ambient is its unsubtracted mean there over the same: what the
    subtraction had to remove. The gate value is the q quantile of the residuals; the median ambient says whether
    the test could fail."""
    imgs = images(cap)
    req = requested_mask(cap)
    pairs = flash_pairs(req)
    if not pairs:
        return {"error": "no lit frame with clean unlit neighbours on both sides"}
    ys, xs = central_roi(imgs[0].shape, roi)
    mean_fo = np.mean([flash_only(cap, imgs, *p)[ys, xs] for p in pairs], axis=0)
    region = mean_fo >= np.quantile(mean_fo, 0.75)
    led_mean = float(mean_fo[region].mean())
    res: dict[str, Any] = {"pairs": len(pairs), "led_only_mean_region": led_mean, "quantile": q}
    if led_mean <= 0:
        return {**res, "error": "no LED signal"}
    clean = [k for k in range(1, len(req)) if not req[k] and not req[k - 1]]
    cs = set(clean)
    per, amb = [], []
    for k in clean:
        a = next((j for j in range(k - 1, 0, -1) if j in cs), None)
        b = next((j for j in range(k + 1, len(req)) if j in cs), None)
        if a is None or b is None or b - a > 2 * MAX_PERIOD:
            continue
        per.append(abs(float(flash_only(cap, imgs, k, a, b)[ys, xs][region].mean())) / led_mean)
        amb.append(float(imgs[k][ys, xs][region].mean()) / led_mean)
    res["null_frames"] = len(per)
    if not per:
        return {**res, "error": "no clean unlit frame with clean neighbours"}
    res["residual_median"] = float(np.median(per))
    res["residual_max"] = float(np.max(per))
    res["residual"] = float(np.quantile(per, q))
    res["ambient_rel_median"] = float(np.median(amb))
    return res


def frame_means(cap: Capture) -> np.ndarray:
    return np.array([f.image().mean() for f in cap.frames])


def flicker_bands(cap: Capture, mains_hz: float = MAINS_HZ) -> dict[str, Any]:
    """2 x mains sinusoid fitted (with the header's row time) to differences of consecutive unlit row profiles; the
    static scene cancels there and what is left is flicker."""
    req = requested_mask(cap)
    f = 2 * mains_hz
    h0 = cap.frames[0].header
    if len({(fr.header.width, fr.header.height) for fr in cap.frames}) > 1:
        raise ValueError("frames have different shapes")
    dt = h0.rolling_shutter_skew_ns * 1e-9 / max(1, h0.height - 1)
    h = h0.height
    t = np.arange(h) * dt
    A = np.stack([np.cos(2 * np.pi * f * t), np.sin(2 * np.pi * f * t), np.ones(h)], 1)
    unl = [k for k in range(len(req)) if not req[k]]
    prof = {k: cap.frames[k].image().mean(1) for k in unl}
    amps = []
    for k in unl:
        if k + 1 in prof:
            c, *_ = np.linalg.lstsq(A, prof[k] - prof[k + 1], rcond=None)
            amps.append(float(np.hypot(c[0], c[1])))
    mean_luma = float(np.mean([prof[k].mean() for k in unl])) if unl else math.nan
    # a zero (or absent) mean luma has no relative flicker amplitude: report None, not inf/NaN
    rel = float(np.median(amps)) / mean_luma if amps and mean_luma > 0 else None
    return {"flicker_hz": f, "row_time_us": dt * 1e6, "exposure_ms": h0.exposure_ns * 1e-6,
            "exposure_in_flicker_periods": h0.exposure_ns * 1e-9 * f,
            "band_amplitude_rel_median": rel,
            "ambient_luma": mean_luma}
