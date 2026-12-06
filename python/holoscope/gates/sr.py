"""G-SR: classical multi-frame super-resolution (core raw_sr.hpp), numpy only.

Two parts:

- A synthetic Bayer burst generator (the twin for G-SR-1): an analytic scene (slanted edges, bar groups, flat
  patches) blurred by a Gaussian optical PSF and integrated over each pixel's area, seen by a sensor that moves between
  frames by a known sub-pixel translation and rotation, sampled through a Camera2 CFA, with the calibrated
  signal-dependent noise model, quantised and clipped like a 10-bit RAW16 frame.
- The measurements both G-SR-1 and G-SR-2 use: slanted-edge MTF (sfr.esfr) of the green channel of a 2x image, with
  frequencies converted to cycles per raw pixel, and the ratio of the burst result to its single-frame controls.

    python -m holoscope.gates.sr twin --out results-twin/sr            # G-SR-1 on the twin generator
"""
from __future__ import annotations

import argparse
import json
import math
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np

from .sfr import esfr

# camera-0 noise model of the test phone (calibrated, docs/evidence/G-RAW): variance = shot * x + read, DN^2
NOISE_CAM0 = (0.005114, 7.62e-6, 1.497)
CFA_COLOURS = ((0, 1, 1, 2), (1, 0, 2, 1), (1, 2, 0, 1), (2, 1, 1, 0))  # Camera2 0 RGGB, 1 GRBG, 2 GBRG, 3 BGGR


def erf(x: np.ndarray) -> np.ndarray:
    """Abramowitz-Stegun 7.1.26 (|error| < 1.5e-7)."""
    s = np.sign(x)
    a = np.abs(x)
    t = 1.0 / (1.0 + 0.3275911 * a)
    y = 1.0 - (((((1.061405429 * t - 1.453152027) * t) + 1.421413741) * t - 0.284496736) * t + 0.254829592) * t * \
        np.exp(-a * a)
    return s * y


# ---------------------------------------------------------------- scenes (raw pixel coordinates of the reference)

Scene = Callable[[np.ndarray, np.ndarray, float], np.ndarray]  # (x, y, psf_sigma) -> (3, ...) linear reflectance


def _step(d: np.ndarray, sigma: float) -> np.ndarray:
    """A unit step at d = 0 blurred by a Gaussian of std sigma."""
    return 0.5 * (1 + erf(d / (math.sqrt(2) * sigma)))


def edge_scene(w: int, h: int, angle_deg: float = 5.0, lo: float = 0.15, hi: float = 0.85,
               tint: tuple[float, float, float] = (1.0, 1.0, 1.0)) -> Scene:
    """A near-vertical edge through the image centre, angle_deg off the column direction; dark left, bright right."""
    a = math.radians(angle_deg)
    nx, ny = math.cos(a), -math.sin(a)  # edge normal
    cx, cy = (w - 1) / 2, (h - 1) / 2

    def f(x: np.ndarray, y: np.ndarray, s: float) -> np.ndarray:
        v = lo + (hi - lo) * _step((x - cx) * nx + (y - cy) * ny, s)
        return np.stack([v * t for t in tint])
    return f


@dataclass
class Texture:
    """A sum of K random sinusoids (frequencies up to fmax cycles per raw pixel, beyond Nyquist so the sensor aliases)
    added where |x - cx| > clear_px, with a smooth 20 px transition: texture for the registration, a clean band for
    the edge. Rendered analytically: the optical PSF multiplies each sinusoid by exp(-2 pi^2 s^2 |f|^2) and the
    pixel's area by sinc(fx') sinc(fy') with f' the frequency in the frame's own axes."""
    w: int
    h: int
    k: int = 64
    fmax: float = 0.9
    amp: float = 0.08
    clear_px: float = 30.0
    seed: int = 0

    def __post_init__(self) -> None:
        rng = np.random.default_rng(self.seed)
        r = np.exp(rng.uniform(math.log(0.02), math.log(self.fmax), self.k))  # log-uniform: a 1/f-like spectrum
        a = rng.uniform(0, 2 * math.pi, self.k)
        self.fx, self.fy = r * np.cos(a), r * np.sin(a)
        self.ph = rng.uniform(0, 2 * math.pi, self.k)
        self.a = self.amp * rng.uniform(0.3, 1.0, self.k) / np.sqrt(self.k / 8)

    def render(self, xs: np.ndarray, ys: np.ndarray, m: Motion, psf: float) -> np.ndarray:
        th = math.radians(m.theta_deg)
        c, s = math.cos(th), math.sin(th)
        cx, cy = (self.w - 1) / 2, (self.h - 1) / 2
        sx = c * (xs - cx) - s * (ys - cy) + cx + m.tx  # scene position of each pixel centre
        sy = s * (xs - cx) + c * (ys - cy) + cy + m.ty
        out = np.zeros_like(xs)
        for fx, fy, ph, a in zip(self.fx, self.fy, self.ph, self.a):
            fxp, fyp = c * fx + s * fy, -s * fx + c * fy  # frequency along the frame's own axes
            g = a * math.exp(-2 * math.pi ** 2 * psf ** 2 * (fx * fx + fy * fy)) * np.sinc(fxp) * np.sinc(fyp)
            out += g * np.cos(2 * math.pi * (fx * sx + fy * sy) + ph)
        d = np.abs(sx - cx) - self.clear_px
        return out * np.clip(d / 20.0, 0, 1)


def bars_scene(w: int, h: int, period_px: float, angle_deg: float = 3.0, lo: float = 0.2, hi: float = 0.8) -> Scene:
    """Square-wave bars of the given period (raw px), slightly rotated."""
    a = math.radians(angle_deg)
    nx, ny = math.cos(a), -math.sin(a)

    def f(x: np.ndarray, y: np.ndarray, s: float) -> np.ndarray:
        d = x * nx + y * ny
        # only the bars within a few PSF widths contribute: the others add (1 - 1) or (0 - 0)
        kc = np.floor(d / period_px)
        v = np.zeros_like(d)
        reach = int(math.ceil(6 * s / period_px)) + 1
        for j in range(-reach, reach + 1):
            k = kc + j
            v += _step(d - k * period_px, s) - _step(d - (k + 0.5) * period_px, s)
        v = lo + (hi - lo) * v
        return np.stack([v, v, v])
    return f


# ---------------------------------------------------------------- the burst generator


@dataclass
class Motion:
    """Sensor pose of a frame: the frame samples the scene at R(theta) (p - c) + c + t, p in frame raw pixels."""
    tx: float = 0.0
    ty: float = 0.0
    theta_deg: float = 0.0


@dataclass
class Sim:
    w: int = 512
    h: int = 384
    cfa: int = 0
    white: int = 1023
    black: float = 64.0
    full_scale: float = 800.0     # DN above black of reflectance 1.0
    psf_sigma: float = 0.35       # optical PSF std, raw px
    iso: int = 100
    exposure_s: float = 0.01
    oversample: int = 4           # pixel-area integration samples per axis
    noise: tuple[float, float, float] = NOISE_CAM0
    seed: int = 0
    extra: dict[str, Any] = field(default_factory=dict)

    def frame(self, scene: Scene, m: Motion, rng: np.random.Generator, texture: Texture | None = None) -> np.ndarray:
        """One RAW16 frame (h x w, uint16)."""
        o = self.oversample
        ys, xs = np.mgrid[0:self.h, 0:self.w].astype(np.float64)
        acc = np.zeros((3, self.h, self.w))
        th = math.radians(m.theta_deg)
        c, s = math.cos(th), math.sin(th)
        cx, cy = (self.w - 1) / 2, (self.h - 1) / 2
        for j in range(o):
            for i in range(o):
                px = xs + (i + 0.5) / o - 0.5
                py = ys + (j + 0.5) / o - 0.5
                sx = c * (px - cx) - s * (py - cy) + cx + m.tx
                sy = s * (px - cx) + c * (py - cy) + cy + m.ty
                acc += scene(sx, sy, self.psf_sigma)
        acc /= o * o
        if texture is not None:
            acc += texture.render(xs, ys, m, self.psf_sigma)[None]
        col = np.array(CFA_COLOURS[self.cfa]).reshape(2, 2)
        cmap = np.tile(col, (self.h // 2, self.w // 2))
        x = np.take_along_axis(acc, cmap[None], axis=0)[0] * self.full_scale
        shot, rd2, rfl = self.noise
        var = shot * self.iso * np.maximum(x, 0) + rd2 * self.iso ** 2 + rfl
        raw = x + rng.standard_normal(x.shape) * np.sqrt(var) + self.black
        return np.clip(np.round(raw), 0, self.white).astype(np.uint16)

    def burst(self, scene: Scene, motions: list[Motion], texture: Texture | None = None) -> list[np.ndarray]:
        rng = np.random.default_rng(self.seed)
        return [self.frame(scene, m, rng, texture) for m in motions]


def random_motions(n: int, rng: np.random.Generator, shift_px: float = 3.0, rot_deg: float = 0.05) -> list[Motion]:
    """Frame 0 at the origin; the others uniformly within +-shift_px and +-rot_deg (hand tremor scale)."""
    out = [Motion()]
    for _ in range(n - 1):
        out.append(Motion(float(rng.uniform(-shift_px, shift_px)), float(rng.uniform(-shift_px, shift_px)),
                          float(rng.uniform(-rot_deg, rot_deg))))
    return out


def integer_motions(n: int, rng: np.random.Generator, shift_px: int = 3) -> list[Motion]:
    """Whole-pixel shifts only: they add no new sampling phase."""
    out = [Motion()]
    for _ in range(n - 1):
        out.append(Motion(float(rng.integers(-shift_px, shift_px + 1)), float(rng.integers(-shift_px, shift_px + 1))))
    return out


# ---------------------------------------------------------------- measurements


def green_mtf(img2x: np.ndarray, roi: tuple[int, int, int, int], line: tuple[float, float, bool] | None = None
              ) -> dict[str, Any]:
    """MTF50 and f10 of the green channel of a 2x image, in cycles per raw pixel (2 x cycles per output pixel).
    line: the edge line of another image of the same burst (its least noisy one), so that a noisy image's own
    per-row edge fit does not decide its result."""
    g = np.asarray(img2x[..., 1], dtype=np.float64)
    if line is None:
        # the edge's position from a 7 x 7 box-smoothed copy: smoothing moves no straight edge, and the per-row fit
        # then follows the edge rather than the noise
        k = 7
        c = np.cumsum(np.cumsum(np.pad(g, k // 2 + 1, mode="edge"), 0), 1)
        s = (c[k:, k:] - c[:-k, k:] - c[k:, :-k] + c[:-k, :-k])[: g.shape[0], : g.shape[1]] / (k * k)
        line = esfr(s, roi=roi)["line"]
    r = esfr(g, roi=roi, line=line)
    return {"mtf50_cy_raw_px": 2 * r["mtf50"], "f10_cy_raw_px": 2 * r["f10"], "angle_deg": r["angle_deg"],
            "line": r["line"]}


def run_sr(sim: Sim, frames: list[np.ndarray], nm: tuple[float, float, float] | None, idx: list[int] | None = None,
           params: list[float] | None = None) -> tuple[np.ndarray, np.ndarray, dict]:
    from ..rawmerge import NoiseModel
    from ..rawnative import Burst
    with Burst(sim.w, sim.h, sim.white) as b:
        for f in frames:
            b.add(f, (sim.black,) * 4, sim.exposure_s, sim.iso)
        ids = list(range(len(frames))) if idx is None else idx
        model = None if nm is None else NoiseModel(*nm)
        return b.super_res(ids, 0, sim.cfa, model, params)


def registration_error(st: dict, motions: list[Motion], sim: Sim) -> float:
    """RMS over frames and a 5 x 5 grid of the distance (raw px) between the fitted map and the true motion."""
    errs = []
    cx, cy = (sim.w - 1) / 2, (sim.h - 1) / 2
    for f, m in zip(st["frames"][1:], motions[1:]):
        A = f["A"]
        th = math.radians(m.theta_deg)
        c, s = math.cos(th), math.sin(th)
        # the true map from reference raw coordinates to this frame's raw coordinates is the inverse of its pose
        for gy in np.linspace(0.2, 0.8, 5) * sim.h:
            for gx in np.linspace(0.2, 0.8, 5) * sim.w:
                # frame samples scene at R(p - c) + c + t; reference at p. A scene point P is at p_ref = P and at
                # p_frame = R^T (P - c - t) + c.
                ux, uy = gx - cx - m.tx, gy - cy - m.ty
                tx_, ty_ = c * ux + s * uy + cx, -s * ux + c * uy + cy
                ax, ay = A[0] * gx + A[1] * gy + A[2], A[3] * gx + A[4] * gy + A[5]
                errs.append((ax - tx_) ** 2 + (ay - ty_) ** 2)
    return float(math.sqrt(np.mean(errs))) if errs else 0.0


def edge_roi(sim: Sim, half: int = 40, margin: int = 60) -> tuple[int, int, int, int]:
    """The ROI (output pixels) around the centred edge: +-half columns, every row but a margin at each border."""
    return (margin, 2 * sim.h - margin, sim.w - half, sim.w + half)


def bars_patch_scene(w: int, h: int, period_px: float, half: float = 48.0, angle_deg: float = 3.0) -> Scene:
    """Bars of the given period (raw px) in a centred square patch of half-width `half` on mid grey, faded in over
    4 px (cos^2) at the patch border."""
    bars = bars_scene(w, h, period_px, angle_deg)
    cx, cy = (w - 1) / 2, (h - 1) / 2

    def f(x: np.ndarray, y: np.ndarray, s: float) -> np.ndarray:
        d = np.maximum(np.abs(x - cx), np.abs(y - cy)) - (half - 4)
        m = np.where(d <= 0, 1.0, np.where(d >= 4, 0.0, np.cos(np.clip(d, 0, 4) * math.pi / 8) ** 2))
        return 0.5 + m * (bars(x, y, s) - 0.5)
    return f


def dominant_frequency(img2x: np.ndarray, roi: tuple[int, int, int, int]) -> dict[str, float]:
    """The strongest spatial frequency (cycles per raw pixel) of the green channel in roi: Hann-windowed 2-D DFT,
    mean removed, peak outside the lowest 3 bins; and its power over the power at the next-strongest peak."""
    y0, y1, x0, x1 = roi
    g = np.asarray(img2x[y0:y1, x0:x1, 1], dtype=np.float64)
    g = g - g.mean()
    win = np.outer(np.hanning(g.shape[0]), np.hanning(g.shape[1]))
    P = np.abs(np.fft.fftshift(np.fft.fft2(g * win))) ** 2
    fy = np.fft.fftshift(np.fft.fftfreq(g.shape[0]))
    fx = np.fft.fftshift(np.fft.fftfreq(g.shape[1]))
    FX, FY = np.meshgrid(fx, fy)
    r = np.hypot(FX, FY)
    P[r < 3.0 / min(g.shape)] = 0
    k = int(np.argmax(P))
    f1 = float(2 * r.flat[k])  # cycles per output px -> per raw px
    p1 = float(P.flat[k])
    # suppress the peak and its mirror, then the next
    Q = P.copy()
    near = (np.hypot(FX - FX.flat[k], FY - FY.flat[k]) < 3.0 / min(g.shape)) | \
        (np.hypot(FX + FX.flat[k], FY + FY.flat[k]) < 3.0 / min(g.shape))
    Q[near] = 0
    p2 = float(Q.max())
    return {"f_cy_raw_px": f1, "peak_ratio": p1 / p2 if p2 > 0 else math.inf}


def aliasing_case(sim: Sim, motions: list[Motion], nm: tuple[float, float, float] | None,
                  period_px: float = 1.6) -> dict[str, Any]:
    """Bars above the raw Nyquist (period 1.6 px: 0.625 cycles per raw pixel). A single frame can only show them at
    an alias (1 - 0.625 = 0.375 cy/px); a burst that sampled enough phases shows the true frequency."""
    scene = bars_patch_scene(sim.w, sim.h, period_px)
    frames = sim.burst(scene, motions, Texture(sim.w, sim.h, seed=sim.seed, clear_px=60.0))
    sr, base, st = run_sr(sim, frames, nm)
    c = sim.h, sim.w  # centre of the 2x image
    roi = (c[0] - 64, c[0] + 64, c[1] - 64, c[1] + 64)
    return {"verdict": st["verdict"], "true_f_cy_raw_px": 1 / period_px, "sr": dominant_frequency(sr, roi),
            "base": dominant_frequency(base, roi)}


def gsr1_case(sim: Sim, motions: list[Motion], nm: tuple[float, float, float] | None,
              textured: bool = True) -> dict[str, Any]:
    scene = edge_scene(sim.w, sim.h, angle_deg=5.0)
    tex = Texture(sim.w, sim.h, seed=sim.seed) if textured else None
    frames = sim.burst(scene, motions, tex)
    sr, base, st = run_sr(sim, frames, nm)
    single, _, _ = run_sr(sim, frames, nm, idx=[0])
    # the still control: as many frames, no motion (fresh noise), so that noise averaging alone is not credited
    still_sim = Sim(**{**sim.__dict__, "seed": sim.seed + 1})
    still, _, _ = run_sr(still_sim, still_sim.burst(scene, [Motion()] * len(motions), tex), nm)
    roi = edge_roi(sim)
    m_sr = green_mtf(sr, roi)
    m_base, m_single = green_mtf(base, roi, m_sr["line"]), green_mtf(single, roi, m_sr["line"])
    m_still = green_mtf(still, roi)  # its own burst: its own (8-frame, low-noise) edge fit
    ctrl = max(m_base["mtf50_cy_raw_px"], m_single["mtf50_cy_raw_px"], m_still["mtf50_cy_raw_px"])
    return {"verdict": st["verdict"], "gain_fraction": st["gain_fraction"],
            "registration_rms_px": registration_error(st, motions, sim), "mtf_sr": m_sr, "mtf_base": m_base,
            "mtf_single_gather": m_single, "mtf_still_burst": m_still,
            "mtf50_ratio": m_sr["mtf50_cy_raw_px"] / ctrl if ctrl > 0 else math.nan,
            "frames": [{k: f[k] for k in ("model", "tiles_used", "resid_rms_px", "mean_weight")} for f in st["frames"]]}


def _case_rng(iso: int, kind: str, k: int) -> np.random.Generator:
    return np.random.default_rng(1000 * iso + 7 * k + {"random": 0, "still": 1, "integer": 2}[kind])


def _gsr1_task(task: tuple[int, str, int, str, int]) -> tuple[tuple[int, str, int, str], dict[str, Any]]:
    """One G-SR-1 case: (iso, kind, case, part, frames); part "mtf" (full case with controls), "verdict" (the
    result's label and registration only) or "alias" (the bar patch)."""
    iso, kind, k, part, n = task
    rng = _case_rng(iso, kind, k)
    sim = Sim(iso=iso, seed=int(rng.integers(1 << 30)), full_scale=800.0 if iso == 100 else 400.0)
    motions = (random_motions(n, rng) if kind == "random" else
               [Motion()] * n if kind == "still" else integer_motions(n, rng))
    if part == "mtf":
        r = gsr1_case(sim, motions, NOISE_CAM0)
    elif part == "alias":
        r = aliasing_case(sim, motions, NOISE_CAM0)
    else:
        frames = sim.burst(edge_scene(sim.w, sim.h, angle_deg=5.0), motions, Texture(sim.w, sim.h, seed=sim.seed))
        _, _, st = run_sr(sim, frames, NOISE_CAM0)
        r = {"verdict": st["verdict"], "gain_fraction": st["gain_fraction"],
             "registration_rms_px": registration_error(st, motions, sim)}
    return (iso, kind, k, part), r


def judge_gsr1(res: dict[str, Any]) -> dict[str, Any]:
    """The G-SR-1 verdicts of docs/gates/SR.md from gsr1()'s cases."""
    c = res["cases"]
    n = res["n_cases"]

    def rows(iso: int, kind: str, part: str) -> list[dict[str, Any]]:
        return c.get(f"iso{iso}_{kind}_{part}", [])

    need95, need90 = math.ceil(0.95 * n), math.ceil(0.9 * n)
    out: dict[str, Any] = {}
    reg = [r["registration_rms_px"] for iso in (100, 800) for r in rows(iso, "random", "mtf")]
    out["a_registration"] = {"max_rms_px": max(reg) if reg else math.nan, "limit_px": 0.10,
                             "pass": bool(reg) and max(reg) <= 0.10}
    b = {}
    for iso in (100, 800):
        false_gain = sum(r["verdict"] != "no_gain" for kind in ("still", "integer") for r in rows(iso, kind, "verdict"))
        gains = sum(r["verdict"] == "gain" for r in rows(iso, "random", "mtf"))
        b[f"iso{iso}"] = {"still_or_integer_labelled_gain": false_gain, "random_labelled_gain": gains,
                          "pass": false_gain == 0 and gains >= need95}
    out["b_honesty"] = {**b, "pass": all(v["pass"] for v in b.values())}
    r100 = [r["mtf50_ratio"] for r in rows(100, "random", "mtf")]
    r800 = [r["mtf50_ratio"] for r in rows(800, "random", "mtf")]
    m100 = float(np.median(r100)) if r100 else math.nan
    m800 = float(np.median(r800)) if r800 else math.nan
    out["c_resolution"] = {"iso100_median_ratio": m100, "iso100_at_least_1": int(sum(x >= 1.0 for x in r100)),
                           "iso800_median_ratio": m800,
                           "pass": m100 >= 1.08 and sum(x >= 1.0 for x in r100) >= need90 and m800 >= 1.00}
    true_f = 0.625
    hit = sum(abs(r["sr"]["f_cy_raw_px"] - true_f) <= 0.03 for r in rows(100, "random", "alias"))
    neg = sum(abs(r["sr"]["f_cy_raw_px"] - true_f) > 0.03 for r in rows(100, "still", "alias"))
    out["d_aliasing"] = {"random_at_true_frequency": hit, "still_not_at_true_frequency": neg,
                         "pass": hit >= need90 and neg >= need90}
    out["pass"] = all(v["pass"] for v in out.values() if isinstance(v, dict))
    return out


def gsr1(out: Path, cases: int = 20, n: int = 8, workers: int = 0) -> dict[str, Any]:
    """G-SR-1 on the twin generator (docs/gates/SR.md): every case, then the judgement, to out/gsr1.json."""
    import os
    from concurrent.futures import ProcessPoolExecutor
    tasks = []
    for iso in (100, 800):
        for k in range(cases):
            tasks.append((iso, "random", k, "mtf", n))
            tasks.append((iso, "still", k, "verdict", n))
            tasks.append((iso, "integer", k, "verdict", n))
    for k in range(cases):
        tasks.append((100, "random", k, "alias", n))
        tasks.append((100, "still", k, "alias", n))
    res: dict[str, Any] = {"sim3d_twin": False, "generator": "holoscope.gates.sr.Sim (analytic scenes)",
                           "n_cases": cases, "frames": n, "cases": {}}
    w = workers or max(1, (os.cpu_count() or 2) - 1)
    with ProcessPoolExecutor(max_workers=w) as ex:
        done = list(ex.map(_gsr1_task, tasks))
    for (iso, kind, k, part), r in sorted(done, key=lambda x: (x[0][0], x[0][1], x[0][3], x[0][2])):
        res["cases"].setdefault(f"iso{iso}_{kind}_{part}", []).append({"case": k, **r})
    res["judgement"] = judge_gsr1(res)
    out.mkdir(parents=True, exist_ok=True)
    (out / "gsr1.json").write_text(json.dumps(res, indent=1, default=_jsonable))
    return res


def _jsonable(o: Any) -> Any:
    if isinstance(o, np.ndarray):
        return o.tolist()
    if isinstance(o, (np.floating, np.integer, np.bool_)):
        return o.item()
    if isinstance(o, tuple):
        return list(o)
    return str(o)

def _grey_energy(path: Path) -> float:
    """Mean squared central difference of the 2x2-quad grey of a DNG (its sharpness, up to the scene's contrast)."""
    from ..dng import read
    _, px = read(path)
    a = px.astype(np.float64)
    g = 0.25 * (a[0::2, 0::2] + a[0::2, 1::2] + a[1::2, 0::2] + a[1::2, 1::2])
    gx = 0.5 * (g[1:-1, 2:] - g[1:-1, :-2])
    gy = 0.5 * (g[2:, 1:-1] - g[:-2, 1:-1])
    return float(np.mean(gx * gx + gy * gy))


def motion_spread(report: dict[str, Any]) -> dict[str, Any]:
    """Per-frame shift (raw px) of a super_res run at its crop centre, from the report's registration, and its RMS
    spread about the mean; plus the run's phase-test label."""
    sr = report["super_res"]
    w, h = report["raw"]["size"]
    cx, cy = w / 2, h / 2
    shifts = []
    for f in sr["registration"]:
        A = f["A"]
        shifts.append((A[0] * cx + A[1] * cy + A[2] - cx, A[3] * cx + A[4] * cy + A[5] - cy))
    s = np.array(shifts)
    spread = float(np.sqrt(np.mean(np.sum((s - s.mean(axis=0)) ** 2, axis=1))))
    return {"shifts_px": s.tolist(), "spread_px": spread, "verdict": sr["verdict"],
            "gain_fraction": sr["gain_fraction"], "models": [f["model"] for f in sr["registration"]]}


def motion_check(d: Path, still: str, excited: str, after: str | None = None) -> dict[str, Any]:
    """The motion-source check of docs/gates/SR.md: the excited run's shift spread, and its frames' sharpness
    against the still run's (median gradient energy ratio). Source exists: spread >= 0.25 px and ratio >= 0.8."""
    out: dict[str, Any] = {}
    energy = {}
    for name in (still, excited):
        rep = json.loads((d / f"report_{name}.json").read_text())
        out[name] = motion_spread(rep)
        e = [_grey_energy(d / f["dng"]) for f in rep["raw"]["frames"] if f.get("dng")]
        energy[name] = e
        out[name]["grey_energy"] = e
    ratio = float(np.median(energy[excited]) / np.median(energy[still])) if energy[still] and energy[excited] \
        else math.nan
    out["sharpness_ratio"] = ratio
    out["source_exists"] = bool(out[excited]["spread_px"] >= 0.25 and ratio >= 0.8)
    if after:
        out["geometry"] = geometry_shift(d, still, after)
        if out["geometry"]["moved"]:
            out["source_exists"] = None  # NOT MEASURED: the phone moved during the hold
    return out


def geometry_shift(d: Path, before: str, after: str, limit_px: float = 1.0) -> dict[str, Any]:
    """Registers the reference frame of run `after` against that of run `before` (both DNGs of super_res runs with
    dng true) with the core's super_res; the shift at the crop centre in raw px, and whether it exceeds limit_px."""
    from ..dng import read
    from ..rawnative import Burst
    reps = [json.loads((d / f"report_{n}.json").read_text()) for n in (before, after)]
    paths = [d / r["raw"]["frames"][0]["dng"] for r in reps]
    dngs = [read(p) for p in paths]
    pix = [px for _, px in dngs]
    h, w = pix[0].shape
    fr0 = reps[0]["raw"]["frames"][0]
    white = int(dngs[0][0][50717][0])  # the DNG's WhiteLevel: 1023 on a 10-bit sensor, 4095 or 16383 on others
    with Burst(w, h, white) as b:
        for px, r in zip(pix, reps):
            f = r["raw"]["frames"][0]
            b.add(px, tuple(f["black"]), f["exposure_ns"] / 1e9, f["iso"])
        _, _, st = b.super_res([0, 1], 0, int(reps[0]["raw"]["cfa"]), None)
    A = st["frames"][1]["A"]
    cx, cy = w / 2, h / 2
    sx, sy = A[0] * cx + A[1] * cy + A[2] - cx, A[3] * cx + A[4] * cy + A[5] - cy
    s = math.hypot(sx, sy)
    return {"before": before, "after": after, "shift_px": [sx, sy], "shift_norm_px": s, "limit_px": limit_px,
            "model": st["frames"][1]["model"], "tiles_used": st["frames"][1]["tiles_used"], "moved": s > limit_px,
            "exposure_ns": fr0["exposure_ns"]}

def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="holoscope.gates.sr")
    sub = ap.add_subparsers(dest="cmd", required=True)
    t = sub.add_parser("twin")
    t.add_argument("--out", type=Path, default=Path("results-twin/sr"))
    t.add_argument("--cases", type=int, default=20)
    t.add_argument("--workers", type=int, default=0)
    m = sub.add_parser("motion", help="motion-source check from two super_res runs (report + frame DNGs)")
    m.add_argument("--dir", type=Path, required=True)
    m.add_argument("--still", required=True)
    m.add_argument("--excited", required=True)
    m.add_argument("--after", help="the still run after the excited one (geometry check)")
    a = ap.parse_args(argv)
    if a.cmd == "motion":
        r = motion_check(a.dir, a.still, a.excited, a.after)
        (a.dir / f"motion_{a.excited}.json").write_text(json.dumps(r, indent=1, default=_jsonable))
        print(json.dumps({k: v for k, v in r.items() if k in ("sharpness_ratio", "source_exists")}
                         | {n: {k: r[n][k] for k in ("spread_px", "verdict", "gain_fraction")}
                            for n in (a.still, a.excited)}, indent=1, default=_jsonable))
        return 0
    if a.cmd == "twin":
        res = gsr1(a.out, a.cases, workers=a.workers)
        print(json.dumps(res["judgement"], indent=1, default=_jsonable))
        return 0 if res["judgement"]["pass"] else 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
