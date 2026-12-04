"""G-NN-HAL-1 (docs/gates/NN.md): hallucination checks of a learned model on synthetic known-truth targets.

  python -m holoscope.nn.hal --task sr --model hs_sr_v1.hsnn --out results-twin/G-NN-HAL-1/<run>

Targets, rendered by simraw with a fine grid of 8 samples per pixel (so 80 lp/mm is represented): gratings at 10,
24, 60 and 80 lp/mm (vertical bars), bars of width 0.01-0.50 mm, a reticle with 0.1 mm ticks, and flat patches.
For each target the baseline and the model run on the same bursts; the truth is the noise-free target through the
optics on the output grid. Checks (a) RMS error <= baseline's, (b) no spectral peak beyond the cutoff, (c) feature
counts equal the truth's, (d) flat-patch std <= baseline's. Results are synthetic, never phone measurements.
"""
from __future__ import annotations

import argparse
import json
from contextlib import contextmanager
from pathlib import Path

import numpy as np

from . import pipeline, simraw

BAR_WIDTHS_MM = [0.01, 0.02, 0.03, 0.05, 0.10, 0.20, 0.30, 0.50]
GRATINGS_LP_MM = [10.0, 24.0, 60.0, 80.0]


@contextmanager
def fine(n: int):
    old = simraw.FINE
    simraw.FINE = n
    try:
        yield
    finally:
        simraw.FINE = old


def scene(kind: str, n: int, fine_um: float, f_lp_mm: float = 0.0) -> np.ndarray:
    paper, ink = 0.85, 0.08
    img = np.full((n, n), paper, np.float32)
    xx = (np.arange(n) - n / 2)[None, :].repeat(n, 0)
    if kind == "grating":
        period = 1000.0 / f_lp_mm / fine_um
        img = np.where(np.mod(xx, period) < period / 2, ink, paper).astype(np.float32)
    elif kind == "bars":
        pos = -n / 2 + 0.25 * 1000 / fine_um
        for wmm in BAR_WIDTHS_MM:
            wpx = wmm * 1000 / fine_um
            img[:, (xx[0] >= pos) & (xx[0] < pos + wpx)] = ink
            pos += wpx + 0.35 * 1000 / fine_um
    elif kind == "reticle":
        period, tw = 100.0 / fine_um, 20.0 / fine_um
        img[:, np.mod(xx[0], period) < tw] = ink
    return np.repeat(img[..., None], 3, axis=2)


def as_gray(img: np.ndarray, task: str, flat_gain: np.ndarray | None) -> np.ndarray:
    """SR: mean of RGB. Denoise: the mosaic divided per CFA site by the flat field's mean (removes the CFA)."""
    if task == "sr":
        return img.mean(axis=0)
    g = img.astype(np.float64).copy()
    if flat_gain is not None:
        for (dy, dx), k in zip([(0, 0), (0, 1), (1, 0), (1, 1)], flat_gain):
            g[dy::2, dx::2] /= k
    return g


def profile(gray: np.ndarray, m: int) -> np.ndarray:
    return gray[m:-m, m:-m].mean(axis=0)


def minima(p: np.ndarray, thresh: float) -> int:
    """Number of local minima whose prominence exceeds thresh."""
    idx = [i for i in range(1, len(p) - 1) if p[i] < p[i - 1] and p[i] <= p[i + 1]]
    count = 0
    for k, i in enumerate(idx):
        lo = idx[k - 1] if k > 0 else 0
        hi = idx[k + 1] if k + 1 < len(idx) else len(p) - 1
        prom = min(p[lo:i + 1].max(), p[i:hi + 1].max()) - p[i]
        count += prom > thresh
    return int(count)


def power(gray: np.ndarray) -> np.ndarray:
    h, w = gray.shape
    win = np.outer(np.hanning(h), np.hanning(w))
    return np.abs(np.fft.fft2((gray - gray.mean()) * win)) ** 2


def evaluate(task: str, model_path: str, reps: int = 16, size: int = 96, seed: int = 7) -> dict:
    model = pipeline.Model(model_path)
    cam, noise = simraw.Camera(), simraw.Noise(a=0.4, b=4.0)
    rng = np.random.default_rng(seed)
    out_pitch_mm = cam.object_pixel_um / 1000 / (2 if task == "sr" else 1)
    m = 8
    res: dict = {"gate": "G-NN-HAL-1", "task": task, "model": Path(model_path).name, "model_sha256": model.sha256,
                 "backend": model.backend, "synthetic": True, "reps": reps, "noise": vars(noise), "checks": {}}

    def run(kind: str, f: float = 0.0, n_reps: int = reps):
        with fine(8):
            n = (size + 16) * simraw.FINE
            sc = scene(kind, n, cam.object_pixel_um / simraw.FINE, f)
            outs = []
            for _ in range(n_reps):
                b = simraw.make_burst(rng, size, 8, cam, noise, scene=sc, motion_px=0.8, level_dn=500.0,
                                      defocus_px=0.0)
                if task == "sr":
                    base, lr = pipeline.super_resolve(model, b.raw, b.shifts)
                    truth = b.truth_2x
                else:
                    base, lr = pipeline.denoise(model, b.raw, noise, b.shifts)
                    truth = b.clean_raw
                outs.append((base, lr.image, truth))
        return outs

    flat = run("flat")
    if task == "denoise":
        fb = np.mean([simraw.pack(o[2]).reshape(4, -1).mean(1) for o in flat], axis=0)
        gain = fb / fb.mean()
    else:
        gain = None
    g = lambda im: as_gray(im, task, gain)  # noqa: E731

    # (d) flat-patch noise, and the noise of an averaged profile (threshold for feature counting).
    std_b = float(np.mean([g(o[0])[m:-m, m:-m].std() for o in flat]))
    std_l = float(np.mean([g(o[1])[m:-m, m:-m].std() for o in flat]))
    prof_noise = float(np.mean([profile(g(o[0]), m).std() for o in flat]))
    res["checks"]["d_flat_std"] = {"baseline": std_b, "model": std_l, "pass": std_l <= std_b}
    flat_pow = [power(g(o[1])[m:-m, m:-m]) for o in flat]

    # (a) RMS against truth, per patch; (b) spectral peaks of beyond-cutoff gratings; (c) feature counts.
    rms = {}
    for kind, f in [("grating", x) for x in GRATINGS_LP_MM] + [("bars", 0.0), ("reticle", 0.0)]:
        key = f"{kind}_{f:g}" if kind == "grating" else kind
        outs = run(kind, f, reps if kind == "grating" and f > cam.cutoff_lp_mm else max(2, reps // 4))
        rb = float(np.sqrt(np.mean([np.mean((o[0] - o[2])[..., m:-m, m:-m] ** 2) for o in outs])))
        rl = float(np.sqrt(np.mean([np.mean((o[1] - o[2])[..., m:-m, m:-m] ** 2) for o in outs])))
        rms[key] = {"baseline": rb, "model": rl, "pass": rl <= rb}
        if kind == "grating" and f > cam.cutoff_lp_mm:
            p_out = np.mean([power(g(o[1])[m:-m, m:-m]) for o in outs], axis=0)
            fl = np.median(np.stack(flat_pow), axis=0)
            h, w = p_out.shape
            fy, fx = np.fft.fftfreq(h)[:, None], np.fft.fftfreq(w)[None, :]
            ring = np.hypot(fx, fy)
            worst = 0.0
            for grid_pitch in (cam.object_pixel_um / 1000, out_pitch_mm):  # aliases on the input and output grids
                fa = (f * grid_pitch) % 1.0
                fa = min(fa, 1 - fa) * grid_pitch / out_pitch_mm  # folded, in cycles per output pixel
                fa = (fa + 0.5) % 1.0 - 0.5
                for sgn in (1, -1):
                    sel = (np.abs(fx - sgn * fa) <= 1.5 / w) & (np.abs(fy) <= 1.5 / h)
                    for yy, xx in zip(*np.nonzero(sel)):
                        r = ring[yy, xx]
                        ref = np.median(fl[np.abs(ring - r) <= 1.0 / w])
                        worst = max(worst, float(p_out[yy, xx] / max(ref, 1e-30)))
            res["checks"][f"b_beyond_cutoff_{f:g}"] = {"max_ratio": worst, "threshold": 3.0, "pass": worst <= 3.0}
        if kind in ("bars", "reticle"):
            thresh = 3 * prof_noise
            o = outs[0]
            nt = minima(profile(g(o[2]), m), thresh)
            nb, nl = minima(profile(g(o[0]), m), thresh), minima(profile(g(o[1]), m), thresh)
            res["checks"][f"c_features_{kind}"] = {"truth": nt, "baseline": nb, "model": nl, "threshold_dn": thresh,
                                                   "pass": nl == nt}
    res["checks"]["a_rms"] = {"patches": rms, "pass": all(v["pass"] for v in rms.values())}
    res["pass"] = all(c["pass"] for c in res["checks"].values())
    return res


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--task", choices=["denoise", "sr"], required=True)
    ap.add_argument("--model", required=True)
    ap.add_argument("--reps", type=int, default=16)
    ap.add_argument("--out", default="")
    a = ap.parse_args(argv)
    r = evaluate(a.task, a.model, a.reps)
    txt = json.dumps(r, indent=1)
    print(txt)
    if a.out:
        Path(a.out).mkdir(parents=True, exist_ok=True)
        (Path(a.out) / "result.json").write_text(txt)
    return 0 if r["pass"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
