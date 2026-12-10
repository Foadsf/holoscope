"""Object-plane measurement, the Python twin of core/src/measure.cpp (docs/MEASURE.md); tests check they agree.

Image points map to millimetres on the plane whose normal is gravity: undistort (radial, inverse form), cast the
pinhole ray, intersect the plane at distance ``height_mm`` along gravity, express the hit in plane axes (the image
x and y axes projected onto the plane).
"""
from __future__ import annotations

import math
from dataclasses import asdict, dataclass, field

import numpy as np


@dataclass
class PlaneModel:
    k1: float = 0.0
    k2: float = 0.0
    cx: float = 0.0
    cy: float = 0.0
    norm: float = 1.0
    f: float = 1.0
    down: list[float] = field(default_factory=lambda: [0.0, 0.0, 1.0])
    height_mm: float = 1.0

    @classmethod
    def for_image(cls, width: int, height: int, f: float, down=(0.0, 0.0, 1.0), height_mm: float = 1.0,
                  k1: float = 0.0, k2: float = 0.0) -> "PlaneModel":
        return cls(k1, k2, (width - 1) / 2.0, (height - 1) / 2.0, 0.5 * math.hypot(width, height), f, list(down),
                   height_mm)

    def params(self) -> list[float]:
        """The C ABI's parameter order (hsp_plane_map)."""
        return [self.k1, self.k2, self.cx, self.cy, self.norm, self.f, *self.down, self.height_mm]

    def to_dict(self) -> dict:
        """JSON-safe: unknown values (NaN) are None, as the app writes them (Plane.toJson)."""
        def safe(v):
            if isinstance(v, (list, tuple)):
                return [safe(x) for x in v]
            return None if isinstance(v, float) and not math.isfinite(v) else v
        return {k: safe(v) for k, v in asdict(self).items()}

    @classmethod
    def from_dict(cls, pm: dict) -> "PlaneModel":
        """The plane_model of an image's metadata; null (unknown) becomes NaN."""
        def num(v):
            return math.nan if v is None else float(v)
        return cls(num(pm["k1"]), num(pm["k2"]), num(pm["cx"]), num(pm["cy"]), num(pm["norm"]), num(pm["f"]),
                   [num(v) for v in pm["down"]], num(pm["height_mm"]))

    def undistort(self, pts) -> np.ndarray:
        p = np.asarray(pts, dtype=np.float64).reshape(-1, 2)
        d = p - (self.cx, self.cy)
        r2 = (d ** 2).sum(1, keepdims=True) / (self.norm * self.norm)
        return np.array((self.cx, self.cy)) + d * (1.0 + self.k1 * r2 + self.k2 * r2 * r2)

    def unit_down(self) -> np.ndarray:
        """down as a unit vector (measure.cpp to_plane); NaN for a zero or non-finite one."""
        d = np.asarray(self.down, dtype=np.float64)
        with np.errstate(divide="ignore", invalid="ignore"):
            n = math.sqrt(d @ d)
            return d / n if n > 0 and math.isfinite(n) else np.full(3, np.nan)

    def axes(self) -> tuple[np.ndarray, np.ndarray]:
        """e1 = camera x without its gravity part, e2 = down x e1; with gravity along x (camera on its side), e2 =
        camera y without its gravity part and e1 = e2 x down (measure.cpp plane_axes)."""
        d = self.unit_down()
        e1 = np.array([1.0 - d[0] * d[0], -d[0] * d[1], -d[0] * d[2]])
        n = math.sqrt(e1 @ e1)
        if n > 1e-6:
            e1 /= n
            return e1, np.array([d[1] * e1[2] - d[2] * e1[1], d[2] * e1[0] - d[0] * e1[2], d[0] * e1[1] - d[1] * e1[0]])
        e2 = np.array([-d[1] * d[0], 1.0 - d[1] * d[1], -d[1] * d[2]])
        e2 /= math.sqrt(e2 @ e2)
        return np.array([e2[1] * d[2] - e2[2] * d[1], e2[2] * d[0] - e2[0] * d[2], e2[0] * d[1] - e2[1] * d[0]]), e2

    def to_plane(self, pts) -> np.ndarray:
        """N x 2 plane coordinates in mm; NaN where the ray misses the plane."""
        u = self.undistort(pts)
        r = np.stack([(u[:, 0] - self.cx) / self.f, (u[:, 1] - self.cy) / self.f, np.ones(len(u))], 1)
        rd = r @ self.unit_down()
        e1, e2 = self.axes()
        with np.errstate(divide="ignore", invalid="ignore"):
            t = np.where(rd > 1e-9, self.height_mm / rd, np.nan)
        return np.stack([t * (r @ e1), t * (r @ e2)], 1)

    def distance(self, p0, p1) -> float:
        a, b = self.to_plane([p0, p1])
        return float(math.hypot(*(b - a)))

    def mm_per_px(self, x: float, y: float) -> tuple[float, float]:
        return (0.5 * self.distance((x - 1.0, y), (x + 1.0, y)), 0.5 * self.distance((x, y - 1.0), (x, y + 1.0)))


def camera_down(sensor_orientation_deg: float, back: bool, accel_device) -> list[float]:
    """Gravity direction in the camera frame from an accelerometer reading in the device frame (camera_down in C++)."""
    a = np.asarray(accel_device, dtype=np.float64)
    n = float(np.sqrt(a @ a))
    if not n > 0:
        raise ValueError("zero accelerometer reading")
    down_dev = -a / n
    th = math.radians(sensor_orientation_deg)
    cam_y = np.array([-math.sin(th), -math.cos(th), 0.0])
    cam_z = np.array([0.0, 0.0, -1.0 if back else 1.0])
    cam_x = np.cross(cam_y, cam_z)
    return [float(cam_x @ down_dev), float(cam_y @ down_dev), float(cam_z @ down_dev)]


def rotate_like(a, b, n) -> list[float]:
    """n turned by the smallest rotation taking unit vector a to unit vector b (Calibration.rotateLike)."""
    a, b, n = (np.asarray(v, dtype=np.float64) for v in (a, b, n))
    v = np.cross(a, b)
    c = float(a @ b)
    if c <= -1 + 1e-12:
        # Antipodal: the 180-degree rotation about any axis perpendicular to a. -n is only that rotation for n
        # perpendicular to the chosen axis, so pick a fixed perpendicular axis and rotate about it.
        e = np.array([1.0, 0.0, 0.0]) if abs(a[0]) <= abs(a[1]) and abs(a[0]) <= abs(a[2]) else (
            np.array([0.0, 1.0, 0.0]) if abs(a[1]) <= abs(a[2]) else np.array([0.0, 0.0, 1.0]))
        u = np.cross(a, e)
        u = u / math.sqrt(u @ u)
        r = 2.0 * (u @ n) * u - n
        return [float(x) for x in r]
    r = n * c + np.cross(v, n) + v * (v @ n) / (1 + c)
    return [float(x) for x in r]


def unit(v) -> list[float]:
    a = np.asarray(v, dtype=np.float64)
    n = float(np.sqrt(a @ a))
    if not n > 0:
        raise ValueError("zero vector")
    return [float(x) for x in a / n]


def tilt_deg(down) -> float:
    d = np.asarray(down, dtype=np.float64)
    return math.degrees(math.acos(max(-1.0, min(1.0, d[2] / math.sqrt(d @ d)))))
