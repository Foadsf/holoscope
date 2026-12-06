"""The sharpening reference (holoscope.sharpen, mirrored by core/src/sharpen.cpp) where H^2 underflows (issue #78)."""
import warnings

import numpy as np
import pytest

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


def _near_frame():
    img = np.full((600, 600), 220.0)
    img[70:270, 70:270] = 30.0
    return img


def test_find_dark_square_accepts_a_square_near_the_frame():
    """Issue #100: find_dark_square accepts a square whose box starts at 64 px, inside edge_roi's 80 px half-width."""
    pytest.importorskip("scipy")
    assert S.find_dark_square(_near_frame())["box"] == [64, 64, 272, 272]


def test_edge_roi_near_the_frame_is_not_empty():
    """Issue #100: edge_roi's l - 80 / t - 80 wrapped to the far side of the image for that box, giving an empty
    strip. The box is find_dark_square's result above, given here so the test needs no scipy."""
    img = _near_frame()
    box = [64, 64, 272, 272]
    for edge in ("left", "top", "right", "bottom"):
        roi, _ = S.edge_roi(img, box, edge)
        assert roi.shape[0] > 0 and roi.shape[1] > 0, edge
        assert roi.min() < 100 < roi.max(), edge  # the strip holds the edge
    left, _ = S.edge_roi(img, box, "left")
    assert left.shape[1] == box[1] + 80  # from the frame to 80 px inside the square
