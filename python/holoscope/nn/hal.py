"""G-NN-HAL-1 (docs/gates/NN.md): hallucination checks of a learned model on synthetic known-truth targets.

  python -m holoscope.nn.hal --task sr --model hs_sr_v1.hsnn --out results-twin/G-NN-HAL-1/<run>

Targets, rendered by simraw with a fine grid of 8 samples per pixel (so 80 lp/mm is represented): gratings at 10,
24, 60 and 80 lp/mm (vertical bars, band-limited to the render grid, so 60 and 80 lp/mm are sinusoids), bars of width 0.01-0.50 mm, a reticle with 0.1 mm ticks, and flat patches.
For each target the baseline and the model run on the same bursts; the truth is the noise-free target through the
optics on the output grid. Checks (a) RMS error <= baseline's, (b) no spectral peak beyond the cutoff, (c) feature
counts equal the truth's, (d) flat-patch std <= baseline's, (e) paper-grain texture kept (noise-corrected band
powers, kurtosis and cross-correlation against the truth). Results are synthetic, never phone measurements.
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
GRAIN_BANDS_LP_MM = [(2.0, 4.0), (4.0, 8.0), (8.0, 16.0)]
GRAIN_SIZE = 160  # sensor pixels: >= 128 x 128 output pixels after the margin crop


def grain_field(n: int, fine_um: float, cutoff_lp_mm: float, seed: int = 1234) -> np.ndarray:
    """Paper-grain stand-in: a seeded Gaussian field with power ~ f^-1.5 between 1 lp/mm and the cutoff, made
    non-Gaussian (fibre-like, positive kurtosis) by an exponential; zero mean, unit std."""
    rng = np.random.default_rng(seed)
    f = np.hypot(np.fft.fftfreq(n)[:, None], np.fft.fftfreq(n)[None, :]) * 1000.0 / fine_um
    amp = np.where((f >= 1.0) & (f <= cutoff_lp_mm), np.maximum(f, 1.0) ** -0.75, 0.0)
    g = np.real(np.fft.ifft2(np.fft.fft2(rng.standard_normal((n, n))) * amp))
    t = np.exp(0.5 * (g - g.mean()) / g.std())
    return (t - t.mean()) / t.std()


@contextmanager
def fine(n: int):
    old = simraw.FINE
    simraw.FINE = n
    try:
        yield
    finally:
        simraw.FINE = old


def grating(xx: np.ndarray, fine_um: float, f_lp_mm: float, paper: float, ink: float) -> np.ndarray:
    """Square-wave bars (ink in the first half period) band-limited to the render grid: the Fourier series keeps only
    the odd harmonics below the fine grid's Nyquist frequency. A rasterised square wave would fold its higher
    harmonics back to low frequencies the optics pass (the 13th harmonic of 60 lp/mm lands near 6 lp/mm on a
    3.9 um grid), so a target meant to carry nothing below the cutoff would carry a visible pattern. At 60 and
    80 lp/mm only the fundamental remains: a pure sinusoid."""
    nyq = 500.0 / fine_um  # lp/mm
    phase = 2 * np.pi * xx * f_lp_mm * fine_um / 1000.0
    s = np.zeros_like(phase)
    k = 1
    while k * f_lp_mm < nyq:
        s += np.sin(k * phase) / k
        k += 2
    return ((paper + ink) / 2 - (paper - ink) / 2 * (4 / np.pi) * s).astype(np.float32)


def beyond_cutoff_ratio(p_out: np.ndarray, flat_pow: np.ndarray, f_lp_mm: float, grid_pitches_mm,
                        out_pitch_mm: float) -> float:
    """HAL-1 (b): the largest ratio of the output power spectrum p_out, at the folded alias frequency of an
    f_lp_mm grating on each sampling grid (pitch in mm), to the median power of the flat patch's spectrum flat_pow
    on the same frequency ring. Spectra are on the output grid (pitch out_pitch_mm), DC at [0, 0]."""
    h, w = p_out.shape
    fy, fx = np.fft.fftfreq(h)[:, None], np.fft.fftfreq(w)[None, :]
    ring = np.hypot(fx, fy)
    worst = 0.0
    for grid_pitch in grid_pitches_mm:
        fa = (f_lp_mm * grid_pitch) % 1.0
        fa = min(fa, 1 - fa) * grid_pitch / out_pitch_mm  # folded, in cycles per output pixel
        fa = (fa + 0.5) % 1.0 - 0.5
        for sgn in (1, -1):
            sel = (np.abs(fx - sgn * fa) <= 1.5 / w) & (np.abs(fy) <= 1.5 / h)
            for yy, xx in zip(*np.nonzero(sel)):
                ref = np.median(flat_pow[np.abs(ring - ring[yy, xx]) <= 1.0 / w])
                worst = max(worst, float(p_out[yy, xx] / max(ref, 1e-30)))
    return worst


def scene(kind: str, n: int, fine_um: float, f_lp_mm: float = 0.0) -> np.ndarray:
    paper, ink = 0.85, 0.08
    img = np.full((n, n), paper, np.float32)
    xx = (np.arange(n) - n / 2)[None, :].repeat(n, 0)
    if kind == "grating":
        img = grating(xx, fine_um, f_lp_mm, paper, ink)
    elif kind == "bars":
        pos = -n / 2 + 0.25 * 1000 / fine_um
        for wmm in BAR_WIDTHS_MM:
            wpx = wmm * 1000 / fine_um
            img[:, (xx[0] >= pos) & (xx[0] < pos + wpx)] = ink
            pos += wpx + 0.35 * 1000 / fine_um
    elif kind == "grain":
        img = (paper * (1.0 + 0.03 * grain_field(n, fine_um, simraw.Camera().cutoff_lp_mm))).astype(np.float32)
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


def _psd(x: np.ndarray) -> np.ndarray:
    h, w = x.shape
    win = np.outer(np.hanning(h), np.hanning(w))
    return np.abs(np.fft.fft2((x - x.mean()) * win)) ** 2


def _radial_lp_mm(shape: tuple[int, int], pitch_mm: float) -> np.ndarray:
    return np.hypot(np.fft.fftfreq(shape[0])[:, None], np.fft.fftfreq(shape[1])[None, :]) / pitch_mm


def grain_stats(a: np.ndarray, b: np.ndarray | None, pitch_mm: float, bands=GRAIN_BANDS_LP_MM) -> dict:
    """Texture statistics of one image pair from independent bursts (b=None: a is noise-free truth). Band powers
    with the pair's own noise power spectrum |F(a - b)|^2 / 2 subtracted, and the 2-16 lp/mm band-passed grain
    (its excess kurtosis; the grain itself is returned for cross-correlation)."""
    if b is None:
        s, img = _psd(a), a
    else:
        s, img = (_psd(a) + _psd(b)) / 2 - _psd(a - b) / 2, (a + b) / 2
    f = _radial_lp_mm(a.shape, pitch_mm)
    powers = [float(s[(f >= lo) & (f < hi)].sum()) for lo, hi in bands]
    lo, hi = bands[0][0], bands[-1][1]
    bp = np.real(np.fft.ifft2(np.fft.fft2(img - img.mean()) * ((f >= lo) & (f < hi))))
    if b is not None:  # remove the residual noise's contribution to the 4th moment of the averaged pair
        nd = np.real(np.fft.ifft2(np.fft.fft2(a - b) * ((f >= lo) & (f < hi)))) / 2
        v_n = float(np.mean(nd ** 2))
    else:
        v_n = 0.0
    m2 = float(np.mean(bp ** 2))
    v_s = max(m2 - v_n, 1e-30)
    m4_s = float(np.mean(bp ** 4)) - 6 * v_s * v_n - 3 * v_n ** 2  # Gaussian noise independent of the grain
    return {"powers": powers, "kurtosis": m4_s / v_s ** 2 - 3.0, "grain": bp}


def _ncc(x: np.ndarray, y: np.ndarray) -> float:
    return float(np.sum(x * y) / np.sqrt(np.sum(x * x) * np.sum(y * y)))


def _box2(x: np.ndarray) -> np.ndarray:
    return 0.25 * (x[0::2, 0::2] + x[1::2, 0::2] + x[0::2, 1::2] + x[1::2, 1::2])


def grain_check(pairs: list[tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray]], pitch_mm: float,
                sr: bool) -> dict:
    """G-NN-HAL-1 (e) / HAL-2 (c) on pairs of (baseline_A, baseline_B, model_A, model_B, reference) grey
    images. For the 2x output the bands up to 16 lp/mm are taken after a 2x2 box average to the input grid, and
    the 16-32 lp/mm power of the 2x output is compared with the reference's."""
    acc: dict = {"baseline": [], "model": []}
    k_ref: list[float] = []
    hi_m, hi_r = [], []
    for ba, bb, la, lb, ref in pairs:
        pit = pitch_mm
        if sr:
            hi_band = [(16.0, 32.0)]
            hi_m.append(grain_stats(la, lb, pitch_mm, hi_band)["powers"][0])
            hi_r.append(grain_stats(ref, None, pitch_mm, hi_band)["powers"][0])
            ba, bb, la, lb, ref = map(_box2, (ba, bb, la, lb, ref))
            pit = 2 * pitch_mm
        r = grain_stats(ref, None, pit)
        k_ref.append(r["kurtosis"])
        for name, x, y in (("baseline", ba, bb), ("model", la, lb)):
            st = grain_stats(x, y, pit)
            acc[name].append({"ratios": [p / q for p, q in zip(st["powers"], r["powers"])],
                              "dkurt": st["kurtosis"] - r["kurtosis"], "ncc": _ncc(st["grain"], r["grain"])})
    mean = {k: {"ratios": np.mean([v["ratios"] for v in acc[k]], axis=0).tolist(),
                "dkurt": float(np.mean([v["dkurt"] for v in acc[k]])),
                "ncc": float(np.mean([v["ncc"] for v in acc[k]]))} for k in acc}
    rm, rb = mean["model"]["ratios"], mean["baseline"]["ratios"]
    ok_band = [0.80 <= x <= 1.25 and abs(x - 1) <= abs(y - 1) + 0.10 for x, y in zip(rm, rb)]
    out = {"bands_lp_mm": GRAIN_BANDS_LP_MM, "baseline": mean["baseline"], "model": mean["model"],
           "band_pass": ok_band, "kurtosis_ref": float(np.mean(k_ref)),
           "kurtosis_pass": abs(mean["model"]["dkurt"]) <= 0.3 + 0.15 * abs(float(np.mean(k_ref))),
           "ncc_pass": mean["model"]["ncc"] >= mean["baseline"]["ncc"] - 0.02, "pairs": len(pairs)}
    passed = all(ok_band) and out["kurtosis_pass"] and out["ncc_pass"]
    if sr:
        ratio = float(np.mean(hi_m) / max(np.mean(hi_r), 1e-30))
        out["band_16_32_ratio"] = ratio
        passed = passed and ratio <= 1.25
    out["pass"] = passed
    return out


def evaluate(task: str, model_path: str, reps: int = 16, size: int = 96, seed: int = 7) -> dict:
    model = pipeline.Model(model_path)
    cam, noise = simraw.Camera(), simraw.Noise(a=0.4, b=4.0)
    rng = np.random.default_rng(seed)
    out_pitch_mm = cam.object_pixel_um / 1000 / (2 if task == "sr" else 1)
    m = 8
    res: dict = {"gate": "G-NN-HAL-1", "task": task, "model": Path(model_path).name, "model_sha256": model.sha256,
                 "backend": model.backend, "synthetic": True, "reps": reps, "noise": vars(noise), "checks": {}}

    def run(kind: str, f: float = 0.0, n_reps: int = reps, sz: int = size, paired: bool = False):
        """paired: bursts 2k and 2k+1 share their motion and differ only in noise."""
        with fine(8):
            n = (sz + 16) * simraw.FINE
            sc = scene(kind, n, cam.object_pixel_um / simraw.FINE, f)
            outs = []
            prev = None
            for i in range(n_reps):
                b = simraw.make_burst(rng, sz, 8, cam, noise, scene=sc, motion_px=0.8, level_dn=500.0,
                                      defocus_px=0.0, shifts=prev.shifts if paired and i % 2 else None)
                prev = b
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
            pitches = (cam.object_pixel_um / 1000, out_pitch_mm)  # aliases on the input and output grids
            worst = beyond_cutoff_ratio(p_out, fl, f, pitches, out_pitch_mm)
            truth_std = float(np.mean([g(o[2])[m:-m, m:-m].std() for o in outs]))
            res["checks"][f"b_beyond_cutoff_{f:g}"] = {
                "max_ratio": worst, "threshold": 3.0, "truth_std_dn": truth_std,
                "baseline_max_ratio": beyond_cutoff_ratio(
                    np.mean([power(g(o[0])[m:-m, m:-m]) for o in outs], axis=0), fl, f, pitches, out_pitch_mm),
                "pass": worst <= 3.0}
        if kind in ("bars", "reticle"):
            thresh = 3 * prof_noise
            o = outs[0]
            nt = minima(profile(g(o[2]), m), thresh)
            nb, nl = minima(profile(g(o[0]), m), thresh), minima(profile(g(o[1]), m), thresh)
            res["checks"][f"c_features_{kind}"] = {"truth": nt, "baseline": nb, "model": nl, "threshold_dn": thresh,
                                                   "pass": nl == nt}
    res["checks"]["a_rms"] = {"patches": rms, "pass": all(v["pass"] for v in rms.values())}

    # (e) paper grain: pairs of bursts of the same grain scene with the same motion and independent noise (frame 0
    # unshifted, so one truth), so A - B holds the output noise only, not texture the two merges align differently.
    go = run("grain", n_reps=2 * max(4, reps // 4), sz=GRAIN_SIZE, paired=True)
    pairs = [(g(a[0])[m:-m, m:-m], g(b[0])[m:-m, m:-m], g(a[1])[m:-m, m:-m], g(b[1])[m:-m, m:-m],
              g(a[2])[m:-m, m:-m]) for a, b in zip(go[0::2], go[1::2])]
    res["checks"]["e_grain"] = grain_check(pairs, out_pitch_mm, task == "sr")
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
