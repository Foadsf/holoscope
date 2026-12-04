"""The optics limits that docs/GATES.md quotes for the test phone, recomputed."""
import math

import pytest

from holoscope.optics import limits


def n950f():
    return limits(4.30, 1.70, 1.40, 10.0, 4032, 3024)


def test_gate_numbers_match_docs():
    lim = n950f()
    assert lim.object_pixel_um == pytest.approx(31.16, abs=0.01)
    assert lim.nyquist_lp_mm == pytest.approx(16.05, abs=0.01)
    assert lim.diffraction_cutoff_lp_mm == pytest.approx(45.99, abs=0.01)
    assert lim.limited_by == "sampling"
    assert lim.dof_mm == pytest.approx(4.93, abs=0.01)
    # G-RES-1 threshold 0.70 L, G-SCALE-2 0.2 DOF/u, G-HEIGHT 0.1 DOF
    assert 0.70 * lim.limit_lp_mm == pytest.approx(11.2, abs=0.05)
    assert max(1.0, 0.2 * lim.dof_mm / lim.object_distance_mm * 100) == pytest.approx(1.0, abs=0.01)
    assert 0.1 * lim.dof_mm == pytest.approx(0.49, abs=0.01)


def test_scaling_laws():
    near, far = limits(4.3, 1.7, 1.4, 10.0, 100, 100), limits(4.3, 1.7, 1.4, 5.0, 100, 100)
    # object pixel grows ~ linearly with distance; NA falls ~ 1/u
    assert far.object_pixel_um / near.object_pixel_um == pytest.approx((200 - 4.3) / (100 - 4.3), rel=1e-9)
    assert far.na_object < near.na_object
    # an optics-limited case: tiny pixels
    assert limits(4.3, 1.7, 0.1, 10.0, 100, 100).limited_by == "optics"


def test_rejects_infinity_and_inside_focal_length():
    with pytest.raises(ValueError):
        limits(4.3, 1.7, 1.4, 0.0, 10, 10)
    with pytest.raises(ValueError):
        limits(4.3, 1.7, 1.4, 1000.0 / 4.0, 10, 10)
    assert math.isfinite(n950f().rayleigh_um)
