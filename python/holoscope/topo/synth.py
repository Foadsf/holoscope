"""Twin truth: a thin-lens renderer of focus stacks of a textured surface with known heights.

Results made from these images are twin results: they test the code, never the phone. The renderer shares no model
with the estimator. It defocuses from the surface geometry and the camera's aperture: a pillbox of diameter
A·v·|1/z − D| on the sensor, convolved with a Gaussian for diffraction and the pixel. It magnifies each slice by its
image distance (focus breathing), then adds shot and read noise and quantises to 8 bits. The estimator sees only the
images and the focus distances a phone would report.

Known simplification: blur is gathered per pixel from the depth at that pixel (no occlusion at depth edges), so
results within a blur radius of a step edge are not representative and the gates exclude them.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np


@dataclass(frozen=True)
class ThinLensCamera:
    f_m: float = 4.30e-3
    f_number: float = 1.70
    pixel_m: float = 1.40e-6
    base_sigma_px: float = 0.6  # diffraction + pixel aperture + demosaic, px
    read_dn: float = 1.0  # read noise, DN (8-bit)
    shot_dn: float = 0.25  # shot noise variance per DN of signal

    @property
    def aperture_m(self) -> float:
        return self.f_m / self.f_number

    def image_distance(self, focus_d: float) -> float:
        return 1.0 / (1.0 / self.f_m - focus_d)

    def blur_diameter_px(self, z_m: np.ndarray, focus_d: float) -> np.ndarray:
        """Geometric blur diameter on the sensor for objects at distance z focused at focus_d diopters."""
        return self.aperture_m * self.image_distance(focus_d) * np.abs(1.0 / z_m - focus_d) / self.pixel_m

    def dof_d(self, focus_d: float, coc_px: float = 2.0) -> float:
        """Depth of field in diopters (full width) for a circle of confusion of coc_px pixels."""
        return 2.0 * coc_px * self.pixel_m / (self.aperture_m * self.image_distance(focus_d))

    def object_pixel_m(self, z_m: float) -> float:
        return self.pixel_m * (z_m - self.f_m) / self.f_m


def printed_texture(h: int, w: int, rng: np.random.Generator, blank: np.ndarray | None = None) -> np.ndarray:
    """Multi-scale random texture in [0, 1] (a print or a wood grain at the phone's sampling)."""
    out = np.zeros((h, w))
    for sigma, amp in ((0.7, 0.5), (2.0, 0.3), (6.0, 0.2)):
        out += amp * _gauss_fft(rng.standard_normal((h, w)), sigma) / max(1e-9, sigma ** -0.5)
    out = (out - out.mean()) / (4.0 * out.std() + 1e-12) + 0.5
    out = np.clip(out, 0.0, 1.0)
    if blank is not None:
        out[blank] = 0.6
    return out


def _gauss_fft(img: np.ndarray, sigma: float) -> np.ndarray:
    h, w = img.shape
    fy, fx = np.fft.fftfreq(h)[:, None], np.fft.rfftfreq(w)[None, :]
    g = np.exp(-2.0 * (np.pi * sigma) ** 2 * (fx * fx + fy * fy))
    return np.fft.irfft2(np.fft.rfft2(img) * g, s=(h, w))


def _psf_otf(radius_px: float, sigma_px: float, shape: tuple[int, int]) -> np.ndarray:
    """OTF of a pillbox of the given radius (4x4 supersampled coverage) convolved with a Gaussian."""
    h, w = shape
    r = int(np.ceil(radius_px)) + 1
    ss = (np.arange(4) + 0.5) / 4 - 0.5
    yy, xx = np.mgrid[-r:r + 1, -r:r + 1].astype(float)
    cov = np.zeros_like(yy)
    for dy in ss:
        for dx in ss:
            cov += ((yy + dy) ** 2 + (xx + dx) ** 2 <= max(radius_px, 0.25) ** 2)
    k = cov / cov.sum()
    pad = np.zeros((h, w))
    pad[:2 * r + 1, :2 * r + 1] = k
    pad = np.roll(pad, (-r, -r), axis=(0, 1))
    fy, fx = np.fft.fftfreq(h)[:, None], np.fft.rfftfreq(w)[None, :]
    return np.fft.rfft2(pad) * np.exp(-2.0 * (np.pi * sigma_px) ** 2 * (fx * fx + fy * fy))


def _resample(img: np.ndarray, scale: float) -> np.ndarray:
    """Slice image from the reference-grid image: slice pixel xs sees reference point c + (xs - c) / scale."""
    if scale == 1.0:
        return img
    h, w = img.shape
    cy, cx = 0.5 * (h - 1), 0.5 * (w - 1)
    ry = np.clip(cy + (np.arange(h) - cy) / scale, 0, h - 1)
    rx = np.clip(cx + (np.arange(w) - cx) / scale, 0, w - 1)
    y0, x0 = np.floor(ry).astype(int), np.floor(rx).astype(int)
    y1, x1 = np.minimum(y0 + 1, h - 1), np.minimum(x0 + 1, w - 1)
    ay, ax = (ry - y0)[:, None], (rx - x0)[None, :]
    top = img[y0][:, x0] * (1 - ax) + img[y0][:, x1] * ax
    bot = img[y1][:, x0] * (1 - ax) + img[y1][:, x1] * ax
    return top * (1 - ay) + bot * ay


def render_stack(z_m: np.ndarray, albedo: np.ndarray, focus_d: np.ndarray, cam: ThinLensCamera,
                 rng: np.random.Generator, breathing: bool = True, level_step_px: float = 0.25,
                 ) -> tuple[list[np.ndarray], np.ndarray]:
    """Renders one 8-bit slice per focus distance. Returns (slices, scale), scale = reference -> slice magnification
    actually applied (the estimator is not given it; it uses its own thin-lens model or a registration)."""
    focus_d = np.asarray(focus_d, dtype=float)
    v = np.array([cam.image_distance(d) for d in focus_d])
    scale = v / v[len(v) // 2] if breathing else np.ones(len(v))
    signal = 255.0 * (0.12 + 0.76 * albedo)
    spec = np.fft.rfft2(signal)
    slices = []
    for d, s in zip(focus_d, scale):
        radius = 0.5 * cam.blur_diameter_px(z_m, d)
        lv = np.rint(radius / level_step_px).astype(int)
        out = np.empty_like(signal)
        for li in np.unique(lv):
            otf = _psf_otf(li * level_step_px, cam.base_sigma_px, signal.shape)
            blurred = np.fft.irfft2(spec * otf, s=signal.shape)
            m = lv == li
            out[m] = blurred[m]
        out = _resample(out, float(s))
        noisy = out + rng.standard_normal(out.shape) * np.sqrt(cam.shot_dn * np.maximum(out, 0) + cam.read_dn ** 2)
        slices.append(np.clip(np.rint(noisy), 0, 255).astype(np.uint8))
    return slices, scale


@dataclass
class StepScene:
    """Tilted plane with two raised blocks (heights toward the camera), as in G-TOPO-TWIN-1."""
    z_m: np.ndarray  # object distance per reference pixel
    albedo: np.ndarray
    base: np.ndarray  # mask of the plane
    blocks: list[tuple[np.ndarray, float]]  # (mask, height above the plane, m)
    blank: np.ndarray  # untextured patch


def step_scene(h: int = 300, w: int = 400, z0_m: float = 0.112, tilt: float = 0.08, steps_m=(2.0e-3, 0.5e-3),
               cam: ThinLensCamera = ThinLensCamera(), seed: int = 0) -> StepScene:
    rng = np.random.default_rng(seed)
    px = cam.object_pixel_m(z0_m)
    xx = (np.arange(w)[None, :] - 0.5 * (w - 1)) * px
    z = np.broadcast_to(z0_m + tilt * xx, (h, w)).copy()
    yy, xg = np.mgrid[0:h, 0:w]
    b1 = (xg >= int(0.12 * w)) & (xg < int(0.42 * w)) & (yy >= int(0.15 * h)) & (yy < int(0.55 * h))
    b2 = (xg >= int(0.58 * w)) & (xg < int(0.88 * w)) & (yy >= int(0.15 * h)) & (yy < int(0.55 * h))
    blank = (xg >= int(0.40 * w)) & (xg < int(0.60 * w)) & (yy >= int(0.72 * h)) & (yy < int(0.92 * h))
    z[b1] -= steps_m[0]
    z[b2] -= steps_m[1]
    base = ~(b1 | b2)
    albedo = printed_texture(h, w, rng, blank)
    return StepScene(z, albedo, base, [(b1, steps_m[0]), (b2, steps_m[1])], blank)
