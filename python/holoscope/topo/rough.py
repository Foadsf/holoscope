"""Roughness from cues a bare phone can see, mapped to Ra by a calibrated monotone law (docs/gates/TOPO.md).

A bare phone samples ~31 um per pixel and resolves heights to ~0.5 mm (focus) or ~20 um (multi-view), so it cannot
measure Ra 0.8-6.3 um directly. What it can see, and what this module measures:

- the lay period of a turned surface (the feed f), from the image spectrum across the lay. For a tool nose radius r,
  Ra ~= f^2 / (32 r), so the period orders turned specimens and, with r unknown, needs calibration;
- the specular lobe width under the near-coaxial LED (rougher means wider), from a tilt sweep: see `lobe_width`;
- texture statistics of the lit image (contrast across the lay, spectral power at the lay harmonics).

`PowerLaw` maps a cue c to Ra by log Ra = a + b log c with b's sign fixed by the physics, and `leave_one_out`
validates it: fit on all specimens but one, predict the one left out, for each in turn. With four specimens (the
GB/T 6060.2-2006 turned plate) the two end specimens are extrapolated; the gate includes them.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

# ISO 2632/I-1975, clause 8, Table 3: mean Ra of a turned specimen within +12 % / -17 % of nominal.
SPECIMEN_TOL_HI, SPECIMEN_TOL_LO = 0.12, -0.17


@dataclass
class LayPeriod:
    period_px: float  # dominant period across the lay, pixels
    angle_deg: float  # direction of the spatial frequency (across the lay), degrees from the image x axis
    strength: float  # peak power over the median power in its annulus (a periodicity contrast)
    harmonic2: float  # power at twice the frequency relative to the fundamental


def _hann2(h: int, w: int) -> np.ndarray:
    return np.outer(np.hanning(h), np.hanning(w))


def lay_period(img: np.ndarray, min_period_px: float = 2.5, max_period_px: float = 64.0) -> LayPeriod:
    """Dominant periodic component of a (lit) image patch: the peak of the windowed power spectrum within the period
    band, refined to sub-bin by a log-parabola through its neighbours along each axis."""
    a = np.asarray(img, dtype=np.float64)
    a = a - a.mean()
    h, w = a.shape
    P = np.abs(np.fft.fftshift(np.fft.fft2(a * _hann2(h, w)))) ** 2
    cy, cx = h // 2, w // 2
    fy = (np.arange(h) - cy) / h
    fx = (np.arange(w) - cx) / w
    FX, FY = np.meshgrid(fx, fy)
    fr = np.hypot(FX, FY)
    band = (fr >= 1.0 / max_period_px) & (fr <= 1.0 / min_period_px) & (FX >= 0)
    Pb = np.where(band, P, 0.0)
    iy, ix = np.unravel_index(int(np.argmax(Pb)), P.shape)

    def refine(line: np.ndarray, i: int) -> float:
        if i <= 0 or i >= len(line) - 1:
            return float(i)
        l0, l1, l2 = np.log(line[i - 1] + 1e-30), np.log(line[i] + 1e-30), np.log(line[i + 1] + 1e-30)
        den = l0 - 2 * l1 + l2
        return float(i) if den >= 0 else i + 0.5 * (l0 - l2) / den

    sx = refine(P[iy, :], ix)
    sy = refine(P[:, ix], iy)
    fxp, fyp = (sx - cx) / w, (sy - cy) / h
    f = float(np.hypot(fxp, fyp))
    ann = band & (np.abs(fr - f) < 2.0 / max(h, w))
    strength = float(P[iy, ix] / max(np.median(P[ann]), 1e-30)) if ann.any() else float("nan")
    i2y, i2x = int(round(cy + 2 * (iy - cy))), int(round(cx + 2 * (ix - cx)))
    h2 = float(P[i2y, i2x] / P[iy, ix]) if 0 <= i2y < h and 0 <= i2x < w else float("nan")
    return LayPeriod(1.0 / f if f > 0 else float("inf"), float(np.degrees(np.arctan2(fyp, fxp))), strength, h2)


def contrast_across_lay(img: np.ndarray, angle_deg: float) -> float:
    """RMS contrast (std / mean) of the profile across the lay: the image averaged along the lay direction."""
    a = np.asarray(img, dtype=np.float64)
    h, w = a.shape
    yy, xx = np.mgrid[0:h, 0:w]
    t = np.cos(np.radians(angle_deg)) * (xx - w / 2) + np.sin(np.radians(angle_deg)) * (yy - h / 2)
    bins = np.round(t).astype(int)
    bins -= bins.min()
    prof = np.bincount(bins.ravel(), a.ravel()) / np.maximum(np.bincount(bins.ravel()), 1)
    n = np.bincount(bins.ravel())
    prof = prof[n > 0.5 * n.max()]
    return float(prof.std() / max(prof.mean(), 1e-12))


def lobe_width(tilt_deg: np.ndarray, intensity: np.ndarray) -> tuple[float, float]:
    """Specular lobe from a tilt sweep: (peak tilt, FWHM) in degrees, from the intensity above its baseline (the
    lowest decile), by the half-maximum crossings with linear interpolation."""
    t = np.asarray(tilt_deg, dtype=np.float64)
    v = np.asarray(intensity, dtype=np.float64)
    o = np.argsort(t)
    t, v = t[o], v[o]
    v = v - np.percentile(v, 10)
    i = int(np.argmax(v))
    if v[i] <= 0:  # flat: no lobe above the floor
        return float(t[i]), float("nan")
    half = 0.5 * v[i]
    lo = i
    while lo > 0 and v[lo] > half:
        lo -= 1
    hi = i
    while hi < len(v) - 1 and v[hi] > half:
        hi += 1
    if v[lo] > half or v[hi] > half:
        return float(t[i]), float("nan")

    def crossing(j: int, k: int) -> float:
        """Linear interpolation of the half-maximum crossing between samples j and k; the midpoint when the two
        samples are equal (a plateau at the crossing)."""
        den = v[k] - v[j]
        return 0.5 * (t[j] + t[k]) if den == 0 else t[j] + (half - v[j]) * (t[k] - t[j]) / den

    return float(t[i]), float(crossing(hi - 1, hi) - crossing(lo, lo + 1))


@dataclass
class PowerLaw:
    """log Ra = a + b log c, with the sign of b fixed (+1: Ra grows with the cue, -1: it falls)."""
    a: float
    b: float

    @classmethod
    def fit(cls, cue: np.ndarray, ra: np.ndarray, sign: int = 1) -> "PowerLaw":
        cue, ra = np.asarray(cue, float), np.asarray(ra, float)
        if len(cue) != len(ra):
            raise ValueError("cue and Ra need the same length")
        if len(cue) < 2 or not np.all(np.isfinite(cue)) or (cue <= 0).any() \
                or not np.all(np.isfinite(ra)) or (ra <= 0).any():
            raise ValueError("PowerLaw.fit needs at least two specimens with positive, finite cue and Ra values")
        x, y = np.log(cue), np.log(ra)
        if np.ptp(x) == 0:
            raise ValueError("need at least two distinct cue values")
        b, a = np.polyfit(x, y, 1)
        if np.sign(b) != sign:  # monotone in the physical direction or flat: the best flat law
            b, a = 0.0, float(y.mean())
        return cls(float(a), float(b))

    def __call__(self, cue) -> np.ndarray:
        c = np.asarray(cue, float)
        if not np.all(np.isfinite(c)) or (c <= 0).any():
            raise ValueError("PowerLaw needs positive, finite cue values")
        return np.exp(self.a + self.b * np.log(c))


def leave_one_out(cue: np.ndarray, ra_nominal: np.ndarray, sign: int = 1) -> list[dict]:
    """For each specimen: the law fitted on the others, its prediction, and whether it lies in the specimen band."""
    cue, ra = np.asarray(cue, float), np.asarray(ra_nominal, float)
    if len(cue) != len(ra) or len(cue) < 3:
        raise ValueError("leave_one_out needs at least three specimens (fitting on one point is not a law)")
    out = []
    for i in range(len(cue)):
        m = np.arange(len(cue)) != i
        law = PowerLaw.fit(cue[m], ra[m], sign)
        pred = float(law(cue[i]))
        rel = pred / ra[i] - 1.0
        out.append({"ra_nominal_um": float(ra[i]), "ra_estimate_um": pred, "relative": rel, "a": law.a, "b": law.b,
                    "pass": bool(SPECIMEN_TOL_LO <= rel <= SPECIMEN_TOL_HI)})
    return out


def spearman(a: np.ndarray, b: np.ndarray) -> float:
    """Rank correlation, ties at their mean rank (gates/shake.py); NaN when either side is constant."""
    from ..gates.shake import spearman as rank_corr
    return rank_corr(np.asarray(a, dtype=np.float64), np.asarray(b, dtype=np.float64))


# ------------------------------------------------------------------------------------------------------------- twin


def turned_profile(x_mm: np.ndarray, feed_mm: float, nose_r_mm: float, rng: np.random.Generator,
                   jitter_um: float = 0.0) -> np.ndarray:
    """Height (um) of an ideal turned profile: a train of tool-nose arcs of radius r at feed f, plus a random
    component of standard deviation jitter_um (built-up edge, vibration)."""
    k = np.floor(x_mm / feed_mm + 0.5)
    u = x_mm - k * feed_mm  # position relative to the nearest arc centre
    z = (nose_r_mm - np.sqrt(np.maximum(nose_r_mm ** 2 - u ** 2, 0.0))) * 1000.0
    if jitter_um > 0:
        n = rng.standard_normal(x_mm.size)
        z = z + jitter_um * np.convolve(n, np.ones(5) / 5, mode="same") * np.sqrt(5)
    return z - z.mean()


def ra_of(z_um: np.ndarray) -> float:
    return float(np.mean(np.abs(z_um - z_um.mean())))


def render_turned(feed_mm: float, nose_r_mm: float, rng: np.random.Generator, size_px: int = 256,
                  obj_px_mm: float = 0.0312, angle_deg: float = 0.0, slope_sigma_deg: float = 1.0,
                  mtf_sigma_px: float = 0.7, noise_dn: float = 1.5, jitter_um: float = 0.0,
                  ) -> tuple[np.ndarray, float]:
    """8-bit image of a flat turned patch under near-coaxial light at normal view, and the profile's Ra (um).

    Brightness follows the local slope across the lay through a Gaussian specular lobe of width slope_sigma_deg
    (plus a diffuse floor), computed on a 16x finer grid and integrated over each pixel, then blurred by the
    system MTF and quantised. Planar specimen only (the plate's cylinders and diffraction are not modelled)."""
    ss = 16
    n = size_px * ss
    x = (np.arange(n) + 0.5) / ss * obj_px_mm
    z = turned_profile(x, feed_mm, nose_r_mm, rng, jitter_um)
    slope = np.degrees(np.arctan(np.gradient(z * 1e-3, x)))
    bright = 0.15 + 0.85 * np.exp(-0.5 * (slope / slope_sigma_deg) ** 2)
    prof = bright.reshape(size_px, ss).mean(1)
    img = np.tile(prof, (size_px, 1))
    if angle_deg:
        yy, xx = np.mgrid[0:size_px, 0:size_px]
        t = np.cos(np.radians(angle_deg)) * xx + np.sin(np.radians(angle_deg)) * yy
        img = np.interp(t % size_px, np.arange(size_px), prof, period=size_px)
    fy, fx = np.fft.fftfreq(size_px)[:, None], np.fft.fftfreq(size_px)[None, :]
    img = np.real(np.fft.ifft2(np.fft.fft2(img) * np.exp(-2 * (np.pi * mtf_sigma_px) ** 2 * (fx ** 2 + fy ** 2))))
    img = 30 + 200 * img + rng.standard_normal(img.shape) * noise_dn
    return np.clip(np.rint(img), 0, 255).astype(np.uint8), ra_of(z)
