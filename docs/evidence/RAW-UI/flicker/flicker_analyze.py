"""Flicker in an HDR bracket's short frames: rolling-shutter banding and frame-level brightness error.

Usage:
  python -I flicker_analyze.py <report.json> <dir with the frame DNGs and the merged DNG>
  python -I flicker_analyze.py --selftest

Each copy of the bracket (-4, -2, 0 EV) is compared row by row with its own 0 EV frame. The ratio profile of the
green CFA rows, scaled by the exposure ratio and with a quadratic trend removed, is fitted with a sinusoid at the
mains banding period P = 10 ms / row time (row time = rolling-shutter skew / rows). The amplitude is reported as a
relative peak, A (0.02 = 2 %). The control is the same fit on one copy's 0 EV frame against another copy's. The
merged DNG is compared with copy 0's 0 EV frame in the same way. Prediction: PREDICTION.md, next to this file.
"""
import json
import os
import sys

import numpy as np

EDGE_ROWS = 16  # rows dropped at each end of the profile


def green_rows(raw, cfa):
    """Row means of the green samples (one per sensor row), from a 2-D CFA array."""
    raw = raw.astype(np.float64)
    # green positions: RGGB/BGGR (0, 3) have G at (0,1) and (1,0); GRBG/GBRG (1, 2) at (0,0) and (1,1)
    if cfa in (0, 3):
        even, odd = raw[0::2, 1::2], raw[1::2, 0::2]
    else:
        even, odd = raw[0::2, 0::2], raw[1::2, 1::2]
    out = np.empty(raw.shape[0])
    out[0::2] = even.mean(axis=1)
    out[1::2] = odd.mean(axis=1)
    return out


def detrend(p):
    """Relative to its mean. The ratio to the 0 EV frame has already removed the scene; the slow trend that is left
    is fitted together with the sinusoid (sine_fit), because a separate detrend over a profile only ~3 periods long
    takes part of the banding with it."""
    return p / np.mean(p) - 1


def sine_fit(r, period):
    """Least-squares amplitude of a sinusoid of this period (rows) in r, fitted jointly with a quadratic trend."""
    y = np.arange(r.size)
    u = np.linspace(-1, 1, r.size)
    w = 2 * np.pi / period
    m = np.column_stack([np.sin(w * y), np.cos(w * y), np.ones_like(r), u, u * u])
    c, *_ = np.linalg.lstsq(m, r, rcond=None)
    return float(np.hypot(c[0], c[1]))


def best_period(r, lo, hi, n=400):
    ps = np.linspace(lo, hi, n)
    a = [sine_fit(r, p) for p in ps]
    return float(ps[int(np.argmax(a))]), float(max(a))


def compare(short, ref, ratio, period):
    """Banding of `short` against `ref` (green row means above black), exposure ratio short/ref."""
    ok = (ref > 4) & (short > 0)
    q = np.where(ok, short / np.where(ok, ref, 1) / ratio, 1.0)
    r = detrend(q)[EDGE_ROWS:-EDGE_ROWS]
    p_best, a_best = best_period(r, 0.5 * period, 2 * period)
    return {"A_at_P": sine_fit(r, period), "P_best_rows": p_best, "A_best": a_best,
            "frame_error": float(np.sum(short[ok]) / np.sum(ref[ok]) / ratio - 1)}


def analyse(report, folder):
    import rawpy

    rep = json.load(open(report))
    raw = rep["raw"]
    frames = raw["frames"]
    cfa = int(raw["cfa"])
    rows = int(raw["size"][1])
    skew = np.median([f["skew_ns"] for f in frames])
    row_ns = skew / rows
    period = 10e6 / row_ns  # 100 Hz intensity at 50 Hz mains
    ev = rep["params"]["ev"]
    n = len(ev)

    def load(name, black):
        with rawpy.imread(os.path.join(folder, name)) as d:
            return green_rows(d.raw_image_visible, cfa) - black

    prof = []
    for f in frames:
        b = float(np.mean(f["black"]))
        prof.append(load(f["dng"], b))
    out = {"row_ns": row_ns, "period_rows": period, "copies": []}
    zero = [c * n + ev.index(0) for c in range(len(frames) // n)]
    for c in range(len(frames) // n):
        ref = c * n + ev.index(0)
        cj = {}
        for k, e in enumerate(ev):
            i = c * n + k
            if e == 0:
                continue
            ratio = frames[i]["exposure_ns"] * frames[i]["iso"] / (frames[ref]["exposure_ns"] * frames[ref]["iso"])
            cj["%+g EV (%.2f ms)" % (e, frames[i]["exposure_ns"] / 1e6)] = compare(prof[i], prof[ref], ratio, period)
        out["copies"].append(cj)
    if len(zero) > 1:
        out["control_0EV_copy1_vs_copy0"] = compare(prof[zero[1]], prof[zero[0]], 1.0, period)
    for m in rep.get("merge", []):
        if m.get("dng") and m["group"] == 0:
            with rawpy.imread(os.path.join(folder, m["dng"])) as d:
                mp = green_rows(d.raw_image_visible, cfa)
            mp = (mp - m["offset"]) / m["scale"]
            out["merged_g0_vs_its_0EV"] = compare(mp, prof[zero[0]], 1.0, period)
    return out


def selftest():
    """Synthetic frames with known banding: the fit must find it, and must not find it where there is none."""
    rng = np.random.default_rng(1)
    h, w = 3024, 400
    y = np.arange(h)[:, None]
    scene = 200 + 150 * np.sin(y / 97.0) + 80 * rng.random((h, 1))
    period = 1234.5
    ok = True
    for amp in (0.0, 0.01, 0.05):
        band = 1 + amp * np.sin(2 * np.pi * y / period + 0.3)
        short = scene * 0.0625 * band + rng.normal(0, 0.5, (h, w))
        ref = scene + rng.normal(0, 2, (h, w))
        r = compare(green_rows(short, 1), green_rows(ref, 1), 0.0625, period)
        got = r["A_at_P"]
        good = abs(got - amp) < 0.004 and (amp == 0 or abs(r["P_best_rows"] / period - 1) < 0.05)
        print("selftest amp %.3f: A_at_P %.4f, P_best %.0f, frame_error %+.4f -> %s"
              % (amp, got, r["P_best_rows"], r["frame_error"], "ok" if good else "FAIL"))
        ok &= good
    print("selftest:", "PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    if sys.argv[1:] == ["--selftest"]:
        sys.exit(selftest())
    print(json.dumps(analyse(sys.argv[1], sys.argv[2]), indent=1))
