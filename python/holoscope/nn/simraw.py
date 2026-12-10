"""Synthetic RAW bursts with known truth: the image-formation model used to train and test the learned enhancement.

Scenes are procedural (dead-leaves textures, card-like line patterns, gratings, slanted edges), so no dataset licence
is involved. The scene is drawn on a fine grid (FINE x finer than the sensor), blurred by the lens's incoherent
diffraction OTF (cutoff from python/holoscope/optics.py), optionally defocused, shifted per frame by sub-pixel
amounts (the burst's micro-motion), integrated over the pixel aperture, sampled through an RGGB colour filter array,
and given Poisson-Gaussian noise with variance a * signal + b (DN), quantised and clipped at the black (0) and white
levels. Everything is numpy and seeded. Results produced with it are synthetic and never phone measurements.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np

FINE = 4  # fine-grid samples per sensor pixel


@dataclass
class Camera:
    """Camera 0 of the test phone at its closest focus (values from optics.py for SM-N950F)."""
    object_pixel_um: float = 31.0     # sensor pixel projected onto the object
    cutoff_lp_mm: float = 46.0        # incoherent diffraction cutoff, object side
    white: float = 1023.0
    black: float = 0.0


@dataclass
class Noise:
    """Variance a * signal + b in DN^2 (signal in DN above black). a is the DN per photo-electron."""
    a: float = 0.5
    b: float = 4.0

    def var(self, signal: np.ndarray) -> np.ndarray:
        return self.a * np.maximum(signal, 0.0) + self.b


@dataclass
class Burst:
    raw: np.ndarray          # (N, H, W) float32 DN, RGGB mosaic, noisy, quantised and clipped
    clean_raw: np.ndarray    # (H, W) float32 DN, frame 0 without noise (the denoiser's truth)
    truth_2x: np.ndarray     # (3, 2H, 2W) float32 DN, ideal RGB on the 2x grid without noise (the SR truth)
    shifts: np.ndarray       # (N, 2) true (dx, dy) of each frame in sensor pixels, frame 0 = (0, 0)
    noise: Noise = field(default_factory=Noise)


# ---------------------------------------------------------------- scenes (reflectance in [0, 1], RGB, fine grid)

def dead_leaves(rng: np.random.Generator, n: int, count: int = 400, rmin: float = 2.0, rmax: float = 0.3) -> np.ndarray:
    """Occluding discs with power-law radii: scale-invariant texture with sharp edges."""
    img = np.zeros((n, n, 3), np.float32) + rng.uniform(0.2, 0.8, 3).astype(np.float32)
    yy, xx = np.mgrid[:n, :n].astype(np.float32)
    rmax_px = rmax * n
    for _ in range(count):
        u = rng.uniform()
        r = (rmin ** -2 - u * (rmin ** -2 - rmax_px ** -2)) ** -0.5  # density ~ 1/r^3
        cx, cy = rng.uniform(-r, n + r, 2)
        m = (xx - cx) ** 2 + (yy - cy) ** 2 < r * r
        img[m] = rng.uniform(0.02, 0.98, 3) * rng.uniform(0.5, 1.0)
    return img


HAL_GRAIN_SEED = 1234  # the G-NN-HAL-1 grain target's seed: never drawn for training (held out)


def grain_field(n: int, fine_um: float, cutoff_lp_mm: float, seed: int = HAL_GRAIN_SEED, slope: float = 1.5,
                shape: float = 0.5) -> np.ndarray:
    """Paper-grain stand-in: a seeded Gaussian field with power ~ f^-slope between 1 lp/mm and the cutoff, made
    non-Gaussian (fibre-like, positive kurtosis) by exp(shape * g); zero mean, unit std."""
    rng = np.random.default_rng(seed)
    f = np.hypot(np.fft.fftfreq(n)[:, None], np.fft.fftfreq(n)[None, :]) * 1000.0 / fine_um
    amp = np.where((f >= 1.0) & (f <= cutoff_lp_mm), np.maximum(f, 1.0) ** (-slope / 2), 0.0)
    g = np.real(np.fft.ifft2(np.fft.fft2(rng.standard_normal((n, n))) * amp))
    t = np.exp(shape * (g - g.mean()) / g.std())
    return (t - t.mean()) / t.std()


def band_limited_square(u: np.ndarray, fine_um: float, f_lp_mm: float, paper: float, ink: float) -> np.ndarray:
    """Square-wave bars along u (fine pixels; ink in the first half period) band-limited to the fine grid: only the
    odd harmonics below its Nyquist frequency are kept, so no harmonic folds back into the optical passband (a
    rasterised square wave at 60 lp/mm on a 3.9 um grid puts its 13th harmonic near 6 lp/mm)."""
    nyq = 500.0 / fine_um  # lp/mm
    if not fine_um > 0:
        raise ValueError("fine_um must be positive")
    if not math.isfinite(f_lp_mm) or f_lp_mm <= 0:
        raise ValueError("f_lp_mm must be finite and positive (0 would loop forever)")
    phase = 2 * np.pi * u * f_lp_mm * fine_um / 1000.0
    s = np.zeros_like(phase, dtype=np.float64)
    k = 1
    while k * f_lp_mm < nyq:
        s += np.sin(k * phase) / k
        k += 2
    return ((paper + ink) / 2 - (paper - ink) / 2 * (4 / np.pi) * s).astype(np.float32)


def _coverage(u: np.ndarray, lo: float, hi: float) -> np.ndarray:
    """Fraction of each fine pixel (unit width along u) inside [lo, hi): anti-aliased edges."""
    return np.clip(np.minimum(u + 0.5, hi) - np.maximum(u - 0.5, lo), 0.0, 1.0)


def _training_grain_seed(rng: np.random.Generator) -> int:
    s = int(rng.integers(0, 2 ** 31 - 1))
    return s + 1 if s == HAL_GRAIN_SEED else s


def paper_grain(rng: np.random.Generator, n: int, fine_um: float, cutoff_lp_mm: float = 46.0) -> np.ndarray:
    """Multiplicative paper texture 1 + c * grain, with random contrast (0-6 % RMS), spectral slope and fibre shape."""
    c = rng.uniform(0.0, 0.06)
    g = grain_field(n, fine_um, cutoff_lp_mm, _training_grain_seed(rng), rng.uniform(1.0, 2.0), rng.uniform(0.0, 0.8))
    return (1.0 + c * g).astype(np.float32)


CARD_KINDS = ("card_lines", "card_reticle", "card_grating")


def card_patterns(rng: np.random.Generator, n: int, fine_um: float, kind: int | None = None) -> np.ndarray:
    """Dark lines of widths 0.01-0.50 mm, reticle-like tick rows and gratings on bright paper (grey, slight tint) with
    paper grain. Edges are anti-aliased (pixel coverage along the line normal) and gratings band-limited to the fine
    grid, so the noise-free truth carries nothing the optics would not pass."""
    paper = rng.uniform(0.75, 0.95)
    ink = rng.uniform(0.03, 0.15)
    img = np.full((n, n), paper, np.float32)
    yy, xx = np.mgrid[:n, :n].astype(np.float32)
    ang = rng.uniform(-np.pi, np.pi)
    c, s = np.cos(ang), np.sin(ang)
    u = (xx - n / 2) * c + (yy - n / 2) * s
    v = -(xx - n / 2) * s + (yy - n / 2) * c
    kind = int(rng.integers(0, 3)) if kind is None else kind
    ink_cov = np.zeros((n, n), np.float32)
    if kind == 0:  # isolated lines of random widths
        pos = -n / 2
        while pos < n / 2:
            wmm = float(rng.choice([0.01, 0.02, 0.03, 0.05, 0.10, 0.20, 0.30, 0.50]))
            wpx = wmm * 1000 / fine_um
            ink_cov = np.maximum(ink_cov, _coverage(u, pos, pos + wpx))
            pos += wpx + rng.uniform(0.15, 0.6) * 1000 / fine_um
    elif kind == 1:  # ticks every 0.1 mm with longer ticks every 0.5 mm (reticle)
        period = 100.0 / fine_um
        tw = rng.uniform(0.015, 0.03) * 1000 / fine_um
        k = np.floor((u + period / 2) / period)
        uc = u - k * period  # distance to the nearest tick centre
        length = np.where(np.mod(k, 5) == 0, 0.6, 0.3) * 1000 / fine_um
        ink_cov = _coverage(uc, -tw / 2, tw / 2) * _coverage(np.abs(v), -1.0, length)
        ink_cov = np.maximum(ink_cov, _coverage(v, -tw / 2, tw / 2))
    else:  # grating of random frequency, up to beyond the optical cutoff, band-limited to the fine grid
        img = band_limited_square(u, fine_um, rng.uniform(2.0, 80.0), paper, ink)
    img = img * (1 - ink_cov) + ink * ink_cov
    if rng.uniform() < 0.8:
        img = img * paper_grain(rng, n, fine_um)
    tint = rng.uniform(0.9, 1.1, 3).astype(np.float32)
    return np.clip(img[..., None] * tint, 0, 1)


def blank_paper(rng: np.random.Generator, n: int, fine_um: float) -> np.ndarray:
    """Blank paper with grain only: the texture a denoiser must keep."""
    img = rng.uniform(0.3, 0.95) * paper_grain(rng, n, fine_um)
    tint = rng.uniform(0.9, 1.1, 3).astype(np.float32)
    return np.clip(img[..., None] * tint, 0, 1)


def slanted_edge(rng: np.random.Generator, n: int) -> np.ndarray:
    ang = np.deg2rad(rng.uniform(2, 8)) + rng.integers(0, 4) * np.pi / 2
    yy, xx = np.mgrid[:n, :n].astype(np.float32)
    side = (xx - n / 2) * np.cos(ang) + (yy - n / 2) * np.sin(ang) > 0
    lo, hi = sorted(rng.uniform(0.03, 0.95, 2))
    img = np.where(side, hi, lo).astype(np.float32)
    return np.repeat(img[..., None], 3, axis=2)


SCENE_KINDS = ("dead_leaves",) + CARD_KINDS + ("paper", "edge")


def random_scene_kind(rng: np.random.Generator, n: int, fine_um: float) -> tuple[np.ndarray, str]:
    """A random training scene and its kind: dead leaves 35 %, card patterns 40 %, blank paper 15 %, edges 10 %."""
    k = rng.uniform()
    if k < 0.35:
        return dead_leaves(rng, n), "dead_leaves"
    if k < 0.75:
        kind = int(rng.integers(0, 3))
        return card_patterns(rng, n, fine_um, kind), CARD_KINDS[kind]
    if k < 0.90:
        return blank_paper(rng, n, fine_um), "paper"
    return slanted_edge(rng, n), "edge"


def random_scene(rng: np.random.Generator, n: int, fine_um: float) -> np.ndarray:
    return random_scene_kind(rng, n, fine_um)[0]


# ---------------------------------------------------------------- image formation

def diffraction_otf(n: int, cutoff_cyc_per_px: float) -> np.ndarray:
    """Incoherent OTF of a circular aperture on an n x n grid (frequencies in cycles per grid pixel)."""
    f = np.fft.fftfreq(n)
    rho = np.hypot(f[None, :], f[:, None]) / cutoff_cyc_per_px
    rho = np.minimum(rho, 1.0)
    return (2 / np.pi * (np.arccos(rho) - rho * np.sqrt(1 - rho * rho))).astype(np.float64)


def render(scene: np.ndarray, cam: Camera, shift_px: tuple[float, float], defocus_sigma_px: float,
           pixel_box: int, step: int, spectrum: np.ndarray | None = None) -> np.ndarray:
    """Blur the fine-grid scene by the optics (+ defocus), shift it by shift_px sensor pixels, integrate over a box
    of pixel_box fine samples and sample every `step` fine samples. Returns (H, W, 3). `spectrum` (the scene's
    per-channel FFT, from scene_spectrum) saves the forward transforms when one scene is rendered many times."""
    n = scene.shape[0]
    fine_um = cam.object_pixel_um / FINE
    otf = diffraction_otf(n, cam.cutoff_lp_mm * fine_um / 1000.0)
    f = np.fft.fftfreq(n)
    fx, fy = f[None, :], f[:, None]
    if defocus_sigma_px > 0:
        s = defocus_sigma_px * FINE
        otf = otf * np.exp(-2 * (np.pi * s) ** 2 * (fx ** 2 + fy ** 2))
    # Pixel aperture (box of pixel_box fine samples, centred) and the sub-pixel shift as a phase ramp.
    otf = otf * np.sinc(fx * pixel_box) * np.sinc(fy * pixel_box)
    dx, dy = shift_px[0] * FINE, shift_px[1] * FINE
    ramp = np.exp(-2j * np.pi * (fx * dx + fy * dy))
    if spectrum is None:
        spectrum = scene_spectrum(scene)
    off = step // 2
    out = np.real(np.fft.ifft2(spectrum * (otf * ramp)[None], axes=(-2, -1)))
    return np.moveaxis(out, 0, -1)[off::step, off::step]


def scene_spectrum(scene: np.ndarray) -> np.ndarray:
    return np.fft.fft2(np.moveaxis(scene, -1, 0), axes=(-2, -1))

def mosaic(rgb: np.ndarray) -> np.ndarray:
    """RGGB: (0,0) R, (0,1) G, (1,0) G, (1,1) B."""
    h, w, _ = rgb.shape
    m = np.empty((h, w), rgb.dtype)
    m[0::2, 0::2] = rgb[0::2, 0::2, 0]
    m[0::2, 1::2] = rgb[0::2, 1::2, 1]
    m[1::2, 0::2] = rgb[1::2, 0::2, 1]
    m[1::2, 1::2] = rgb[1::2, 1::2, 2]
    return m


def pack(raw: np.ndarray) -> np.ndarray:
    """(..., H, W) RGGB mosaic -> (..., 4, H/2, W/2) planes R, G1, G2, B."""
    return np.stack([raw[..., 0::2, 0::2], raw[..., 0::2, 1::2], raw[..., 1::2, 0::2], raw[..., 1::2, 1::2]], axis=-3)


def unpack(p: np.ndarray) -> np.ndarray:
    h, w = p.shape[-2:]
    raw = np.empty(p.shape[:-3] + (2 * h, 2 * w), p.dtype)
    raw[..., 0::2, 0::2], raw[..., 0::2, 1::2] = p[..., 0, :, :], p[..., 1, :, :]
    raw[..., 1::2, 0::2], raw[..., 1::2, 1::2] = p[..., 2, :, :], p[..., 3, :, :]
    return raw


def add_noise(rng: np.random.Generator, clean: np.ndarray, noise: Noise, cam: Camera) -> np.ndarray:
    if not noise.a > 0:
        raise ValueError("Noise.a must be positive (DN per photo-electron)")
    if not noise.b >= 0 or not math.isfinite(noise.b):
        raise ValueError("Noise.b must be finite and non-negative")
    electrons = np.maximum(clean, 0) / noise.a
    shot = rng.poisson(electrons).astype(np.float64) * noise.a
    read = rng.normal(0.0, np.sqrt(noise.b), clean.shape)
    return np.clip(np.round(shot + read), cam.black, cam.white).astype(np.float32)


def make_burst(rng: np.random.Generator, size: int = 64, frames: int = 8, cam: Camera | None = None,
               noise: Noise | None = None, scene: np.ndarray | None = None, motion_px: float = 1.5,
               level_dn: float | None = None, defocus_px: float | None = None,
               shifts: np.ndarray | None = None) -> Burst:
    """A burst of `frames` RAW frames of size x size sensor pixels (size even) with truths. motion_px is the std of
    the per-frame shift in sensor pixels; `shifts` ((frames, 2), frame 0 = (0, 0)) replaces the random draw, so two
    bursts can share their motion and differ only in noise."""
    cam = cam or Camera()
    noise = noise or Noise()
    if frames < 1:
        raise ValueError("make_burst needs at least one frame")
    if size < 2 or size % 2:
        raise ValueError("make_burst needs an even size of at least 2")
    margin = 8  # sensor pixels of margin against the periodic FFT boundary
    n = (size + 2 * margin) * FINE
    fine_um = cam.object_pixel_um / FINE
    if scene is None:
        scene = random_scene(rng, n, fine_um)
    level = level_dn if level_dn is not None else float(np.exp(rng.uniform(np.log(40), np.log(900))))
    defocus = defocus_px if defocus_px is not None else float(rng.uniform(0, 0.6))
    if shifts is None:
        shifts = np.zeros((frames, 2))
        shifts[1:] = rng.normal(0, motion_px, (frames - 1, 2))
    else:
        shifts = np.array(shifts, np.float64).reshape(frames, 2)
    gain = level / max(float(scene.mean()), 1e-3)
    sl = slice(margin, margin + size)
    spec = scene_spectrum(scene)
    raws = []
    clean0 = None
    for i in range(frames):
        rgb = render(scene, cam, (shifts[i, 0], shifts[i, 1]), defocus, FINE, FINE, spec)[sl, sl] * gain
        clean = np.clip(mosaic(rgb), None, cam.white)
        if i == 0:
            clean0 = clean.astype(np.float32)
        raws.append(add_noise(rng, clean, noise, cam))
    # SR truth: the same optics (+ defocus) seen by an ideal sensor with half the pixel pitch, full RGB.
    t2 = render(scene, cam, (0.0, 0.0), defocus, FINE // 2, FINE // 2, spec)[2 * margin:2 * (margin + size),
                                                                       2 * margin:2 * (margin + size)] * gain
    # Geometry: sensor pixel x is fine sample 4x + 2 and 2x-grid pixel u is fine sample 2u + 1, so u = 2x + 0.5.
    # Frame i shows the scene moved by shifts[i]: a point at x in frame 0 is at x + shifts[i] in frame i.
    return Burst(np.stack(raws), clean0, np.clip(np.moveaxis(t2, 2, 0), None, cam.white).astype(np.float32),
                 shifts, noise)
