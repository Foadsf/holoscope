"""The curved-surface model: flat it is the plane model; bent, lengths along it are the surface's own (arc length)."""
from __future__ import annotations

import math

import numpy as np
import pytest

from holoscope.measure import PlaneModel, camera_down
from holoscope.shape import ShapeModel

ACCEL = [0.22, 2.78, 9.81]


def base() -> PlaneModel:
    return PlaneModel.for_image(4032, 3024, 3400.0, camera_down(90, True, ACCEL), 107.5, 0.006, -0.01)


def test_flat_surface_is_the_plane():
    pts = np.array([[100.0, 200.0], [2015.5, 1511.5], [3900.0, 2900.0], [10.0, 3000.0]])
    assert np.abs(ShapeModel.from_plane(base()).to_plane(pts) - base().to_plane(pts)).max() == 0.0


def test_bent_card_keeps_its_printed_length():
    """A card bent into a cylinder h = a X^2: the coordinate along it is the exact arc length within 2e-5 mm out to
    +-30 mm, where a plane would read it short by the slope's cosine."""
    a = 1e-3
    m = ShapeModel.from_plane(base(), hxx=a)
    pts = np.array([[2150.0, 1500.0], [3000.0, 1511.5], [3850.0, 1520.0]])  # X from about -30 to +30 mm
    X, _ = m.surface_hits(pts)
    arc = [(x * math.sqrt(1 + 4 * a * a * x * x) + math.asinh(2 * a * x) / (2 * a)) / 2 for x in X]
    assert np.abs(X).max() < 31.0
    assert m.to_plane(pts)[:, 0] == pytest.approx(arc, abs=2e-5)
    # negative control: the flat model misses the bend by far more than that
    assert np.abs(base().to_plane(pts)[:, 0] - np.array(arc)).max() > 0.05


def test_surface_hit_lies_on_the_surface():
    m = ShapeModel.from_plane(base(), hxx=8e-4, hxy=-3e-4, hyy=5e-4)
    pts = np.array([[500.0, 400.0], [3500.0, 2600.0]])
    X, Y = m.surface_hits(pts)
    u = m.undistort(pts)
    r = np.stack([(u[:, 0] - m.cx) / m.f, (u[:, 1] - m.cy) / m.f, np.ones(2)], 1)
    e1, e2 = m.axes()
    t = X / (r @ e1)
    depth = t * (r @ np.asarray(m.down))
    assert depth == pytest.approx(m.height_mm - m.height(X, Y), abs=1e-7)
