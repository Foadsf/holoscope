"""A gently curved object surface: the plane model (holoscope.measure) plus a quadratic height map, for the joint fit
of the card's shape with the lens (docs/GATES.md: the card is not flat, and its shape and the distortion are
estimated jointly).

The surface lies ``h(X, Y) = hxx X^2 + hxy X Y + hyy Y^2`` mm closer to the camera than the plane, with (X, Y) the plane
coordinates of PlaneModel (origin where the plane normal through the camera centre meets the plane). Linear terms are
left out: they are a tilt, which the plane's own pose carries. ``to_plane`` intersects each ray with the surface and
returns coordinates along the surface (a second-order arc-length correction), so a ruler printed on a bent card keeps
its printed pitch. Host-side only for now: the app and the C core still use the plane.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from .measure import PlaneModel

SHAPE_TERMS = ("hxx", "hxy", "hyy")


@dataclass
class ShapeModel(PlaneModel):
    hxx: float = 0.0
    hxy: float = 0.0
    hyy: float = 0.0

    @classmethod
    def from_plane(cls, m: PlaneModel, hxx: float = 0.0, hxy: float = 0.0, hyy: float = 0.0) -> "ShapeModel":
        return cls(m.k1, m.k2, m.cx, m.cy, m.norm, m.f, list(m.down), m.height_mm, hxx, hxy, hyy)

    def height(self, X: np.ndarray, Y: np.ndarray) -> np.ndarray:
        return self.hxx * X * X + self.hxy * X * Y + self.hyy * Y * Y

    def surface_hits(self, pts, iters: int = 12) -> tuple[np.ndarray, np.ndarray]:
        """Plane coordinates (X, Y) of each ray's hit on the curved surface (projected onto the plane)."""
        u = self.undistort(pts)
        r = np.stack([(u[:, 0] - self.cx) / self.f, (u[:, 1] - self.cy) / self.f, np.ones(len(u))], 1)
        rd = r @ np.asarray(self.down, dtype=np.float64)
        e1, e2 = self.axes()
        a, b = r @ e1, r @ e2
        with np.errstate(divide="ignore", invalid="ignore"):
            t = np.where(rd > 1e-9, self.height_mm / rd, np.nan)
            for _ in range(iters):
                t = (self.height_mm - self.height(t * a, t * b)) / rd
        return t * a, t * b

    def to_plane(self, pts) -> np.ndarray:
        """N x 2 coordinates along the surface, mm: the projected hit plus, to second order in the slope, the extra
        length of the surface from the origin along each axis."""
        X, Y = self.surface_hits(pts)
        a, b, c = self.hxx, self.hxy, self.hyy
        Xd = X + 0.5 * (4 * a * a * X ** 3 / 3 + 2 * a * b * Y * X * X + b * b * Y * Y * X)
        Yd = Y + 0.5 * (4 * c * c * Y ** 3 / 3 + 2 * b * c * X * Y * Y + b * b * X * X * Y)
        return np.stack([Xd, Yd], 1)
