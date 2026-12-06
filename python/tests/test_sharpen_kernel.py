"""The sharpening reference (holoscope.sharpen, mirrored by core/src/sharpen.cpp) where H^2 underflows (issue #78)."""
import warnings

import numpy as np

from holoscope import sharpen as S


def test_kernel_without_regularisation_is_finite():
    # c = 0 (a noise-free spectrum) and a wide PSF: H^2 underflows to 0 at the grid's corners
    with warnings.catch_warnings():
        warnings.simplefilter("error")  # no 0/0 or x/0 on the way
        k = S.design_kernel(6.5, 0.0)
    assert np.isfinite(k).all()
    assert abs(k.sum() - 1.0) < 1e-9


def test_kernel_unchanged_where_nothing_underflows():
    f = np.hypot(*np.meshgrid(np.fft.fftfreq(S.GRID), np.fft.fftfreq(S.GRID), indexing="ij"))
    h = S.gaussian_otf(f, 2.72)
    w = S.gaussian_otf(f, S.TARGET * 2.72) * h / (h ** 2 + 0.2 * f ** 2)
    w[0, 0] = 1.0
    k = np.fft.fftshift(np.real(np.fft.ifft2(w)))
    q = S.KSIZE // 2
    k = k[S.GRID // 2 - q: S.GRID // 2 + q + 1, S.GRID // 2 - q: S.GRID // 2 + q + 1]
    assert np.array_equal(S.design_kernel(2.72, 0.2), k / k.sum())


def test_prior_amplitude_skips_underflowed_bins():
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        a = S.prior_amplitude(np.ones(S.RADIAL_BINS), 0.5, 120.0)
    assert np.isfinite(a) and a > 0
