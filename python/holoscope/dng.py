"""DNG writer and reader, the twin of core/src/dng.cpp (same bytes for the same inputs; tests/test_raw.py checks it).

One uncompressed 16-bit CFA image in IFD0 with the colour, black/white level and noise metadata a raw converter needs.
Layout: "II*\\0", IFD0 at offset 8 with tags ascending, then every value longer than 4 bytes in tag order (each padded
to an even length), then the single strip of little-endian samples.
"""
from __future__ import annotations

import math
import struct
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np

# Camera2 SENSOR_INFO_COLOR_FILTER_ARRANGEMENT -> 2x2 colours row-major (0 R, 1 G, 2 B)
CFA_PATTERNS = {0: (0, 1, 1, 2), 1: (1, 0, 2, 1), 2: (1, 2, 0, 1), 3: (2, 1, 1, 0)}
CFA_NAMES = {0: "RGGB", 1: "GRBG", 2: "GBRG", 3: "BGGR"}
MAT_DEN = 1048576.0
BYTE, ASCII, SHORT, LONG, RATIONAL, SRATIONAL, DOUBLE = 1, 2, 3, 4, 5, 10, 12
_TYPE_SIZE = {BYTE: 1, ASCII: 1, SHORT: 2, LONG: 4, RATIONAL: 8, SRATIONAL: 8, DOUBLE: 8, 7: 1, 8: 2, 9: 4, 11: 4}

IDENTITY = (1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0)


@dataclass
class DngMeta:
    width: int = 0
    height: int = 0
    cfa: int = 0
    black: tuple[float, float, float, float] = (0.0, 0.0, 0.0, 0.0)
    white: float = 1023.0
    color_matrix1: tuple[float, ...] = IDENTITY
    color_matrix2: tuple[float, ...] = IDENTITY
    forward_matrix1: tuple[float, ...] = (0.0,) * 9
    forward_matrix2: tuple[float, ...] = (0.0,) * 9
    calibration1: tuple[float, ...] = IDENTITY
    calibration2: tuple[float, ...] = IDENTITY
    illuminant1: int = 21
    illuminant2: int = 17
    has_matrix2: bool = True
    has_forward: bool = False
    as_shot_neutral: tuple[float, float, float] = (1.0, 1.0, 1.0)
    orientation: int = 1
    exposure_s: float = 0.0
    fnumber: float = 0.0
    focal_mm: float = 0.0
    iso: int = 0
    baseline_exposure: float = 0.0
    noise_profile: tuple[float, ...] = ()
    make: str = ""
    model: str = ""
    unique_model: str = ""
    software: str = ""
    datetime: str = ""
    description: str = ""
    extra: dict[str, Any] = field(default_factory=dict)


def _rnd(x: float) -> int:
    """std::llround: half away from zero."""
    return int(math.copysign(math.floor(abs(x) + 0.5), x))


class _Ifd:
    def __init__(self) -> None:
        self.e: list[tuple[int, int, int, bytes]] = []

    def add(self, tag: int, typ: int, count: int, data: bytes) -> None:
        self.e.append((tag, typ, count, data))

    def shorts(self, tag: int, v: list[int]) -> None:
        self.add(tag, SHORT, len(v), b"".join(struct.pack("<H", x & 0xFFFF) for x in v))

    def longs(self, tag: int, v: list[int]) -> None:
        self.add(tag, LONG, len(v), b"".join(struct.pack("<I", x & 0xFFFFFFFF) for x in v))

    def bytes_(self, tag: int, v: list[int]) -> None:
        self.add(tag, BYTE, len(v), bytes(v))

    def ascii(self, tag: int, s: str) -> None:
        d = s.encode("utf-8", "replace") + b"\0"  # as the app hands the core (jni_raw.cpp jstr)
        self.add(tag, ASCII, len(d), d)

    def rationals(self, tag: int, v: list[float], den: float) -> None:
        out = b""
        for x in v:
            n = min(max(_rnd(x * den), 0), 0xFFFFFFFF)
            out += struct.pack("<II", n, int(den))
        self.add(tag, RATIONAL, len(v), out)

    def srationals(self, tag: int, v: list[float], den: float) -> None:
        out = b""
        for x in v:
            n = min(max(_rnd(x * den), -(2 ** 31)), 2 ** 31 - 1)
            out += struct.pack("<ii", n, int(den))
        self.add(tag, SRATIONAL, len(v), out)

    def doubles(self, tag: int, v: list[float]) -> None:
        self.add(tag, DOUBLE, len(v), struct.pack("<%dd" % len(v), *v))


def encode(pixels: np.ndarray, m: DngMeta) -> bytes:
    """The DNG bytes of a (height, width) uint16 CFA image; m.width/m.height must match."""
    px = np.ascontiguousarray(pixels, dtype="<u2")
    if px.shape != (m.height, m.width) or m.width <= 0 or m.height <= 0 or m.width > 65535 or m.height > 65535:
        raise ValueError("pixels do not match the metadata size")
    if m.cfa not in CFA_PATTERNS:
        raise ValueError(f"unknown CFA layout {m.cfa}")
    pat = CFA_PATTERNS[m.cfa]
    f = _Ifd()
    f.longs(254, [0])
    f.longs(256, [m.width])
    f.longs(257, [m.height])
    f.shorts(258, [16])
    f.shorts(259, [1])
    f.shorts(262, [32803])
    if m.description:
        f.ascii(270, m.description)
    f.ascii(271, m.make or "unknown")
    f.ascii(272, m.model or "unknown")
    f.longs(273, [0])
    f.shorts(274, [m.orientation if 1 <= m.orientation <= 8 else 1])
    f.shorts(277, [1])
    f.longs(278, [m.height])
    f.longs(279, [m.width * m.height * 2])
    f.shorts(284, [1])
    if m.software:
        f.ascii(305, m.software)
    if m.datetime:
        f.ascii(306, m.datetime)
    f.shorts(33421, [2, 2])
    f.bytes_(33422, list(pat))
    if m.exposure_s > 0:
        f.rationals(33434, [m.exposure_s], 1e9 if m.exposure_s < 4.0 else 1e3)
    if m.fnumber > 0:
        f.rationals(33437, [m.fnumber], 1000.0)
    if m.iso > 0:
        f.shorts(34855, [min(m.iso, 65535)])
    if m.focal_mm > 0:
        f.rationals(37386, [m.focal_mm], 1000.0)
    f.bytes_(50706, [1, 4, 0, 0])
    f.bytes_(50707, [1, 1, 0, 0])
    f.ascii(50708, m.unique_model or m.model or "unknown")
    f.bytes_(50710, [0, 1, 2])
    f.shorts(50711, [1])
    f.shorts(50713, [2, 2])
    f.rationals(50714, list(m.black), 256.0)
    f.longs(50717, [_rnd(m.white)])
    f.srationals(50721, list(m.color_matrix1), MAT_DEN)
    if m.has_matrix2:
        f.srationals(50722, list(m.color_matrix2), MAT_DEN)
    f.srationals(50723, list(m.calibration1), MAT_DEN)
    if m.has_matrix2:
        f.srationals(50724, list(m.calibration2), MAT_DEN)
    f.rationals(50728, list(m.as_shot_neutral), MAT_DEN)
    f.srationals(50730, [m.baseline_exposure], 1000.0)
    f.shorts(50778, [m.illuminant1])
    if m.has_matrix2:
        f.shorts(50779, [m.illuminant2])
    if m.has_forward:
        f.srationals(50964, list(m.forward_matrix1), MAT_DEN)
        if m.has_matrix2:
            f.srationals(50965, list(m.forward_matrix2), MAT_DEN)
    if len(m.noise_profile) == 6:
        f.doubles(51041, list(m.noise_profile))

    n = len(f.e)
    off = 8 + 2 + 12 * n + 4
    offs = []
    for _, _, _, d in f.e:
        if len(d) > 4:
            offs.append(off)
            off += (len(d) + 1) & ~1
        else:
            offs.append(0)
    strip = off
    out = bytearray(b"II*\0" + struct.pack("<IH", 8, n))
    for (tag, typ, count, d), o in zip(f.e, offs):
        if tag == 273:
            d = struct.pack("<I", strip)
        out += struct.pack("<HHI", tag, typ, count)
        out += struct.pack("<I", o) if len(d) > 4 else d.ljust(4, b"\0")
    out += struct.pack("<I", 0)
    for _, _, _, d in f.e:
        if len(d) > 4:
            out += d + (b"\0" if len(d) & 1 else b"")
    assert len(out) == strip
    out += px.tobytes()
    return bytes(out)


def write(path: str | Path, pixels: np.ndarray, m: DngMeta) -> None:
    Path(path).write_bytes(encode(pixels, m))


def read(path: str | Path | bytes) -> tuple[dict[int, Any], np.ndarray]:
    """Tags of IFD0 (tag -> tuple of values; ASCII as str) and the CFA image of a DNG written by this module or the
    core. Not a general TIFF reader: one IFD, one uncompressed 16-bit strip."""
    b = path if isinstance(path, (bytes, bytearray)) else Path(path).read_bytes()
    if len(b) < 8 or b[:4] != b"II*\0":
        raise ValueError("not a little-endian TIFF")
    (ifd,) = struct.unpack_from("<I", b, 4)
    if ifd + 2 > len(b):
        raise ValueError("IFD offset outside the file")
    (n,) = struct.unpack_from("<H", b, ifd)
    if ifd + 2 + 12 * n > len(b):
        raise ValueError("IFD entries run past the end of the file")
    tags: dict[int, Any] = {}
    for i in range(n):
        tag, typ, count = struct.unpack_from("<HHI", b, ifd + 2 + 12 * i)
        size = _TYPE_SIZE.get(typ, 1) * count
        pos = ifd + 2 + 12 * i + 8 if size <= 4 else struct.unpack_from("<I", b, ifd + 2 + 12 * i + 8)[0]
        if pos + size > len(b):
            raise ValueError(f"tag {tag}: value runs past the end of the file")
        raw = b[pos: pos + size]
        if typ == ASCII:
            tags[tag] = raw.rstrip(b"\0").decode("utf-8", "replace")
        elif typ == BYTE:
            tags[tag] = tuple(raw)
        elif typ == SHORT:
            tags[tag] = struct.unpack("<%dH" % count, raw)
        elif typ == LONG:
            tags[tag] = struct.unpack("<%dI" % count, raw)
        elif typ == RATIONAL:
            v = struct.unpack("<%dI" % (2 * count), raw)
            tags[tag] = tuple(v[2 * k] / v[2 * k + 1] if v[2 * k + 1] else 0.0 for k in range(count))
        elif typ == SRATIONAL:
            v = struct.unpack("<%di" % (2 * count), raw)
            tags[tag] = tuple(v[2 * k] / v[2 * k + 1] if v[2 * k + 1] else 0.0 for k in range(count))
        elif typ == DOUBLE:
            tags[tag] = struct.unpack("<%dd" % count, raw)
        else:
            tags[tag] = raw
    if 256 not in tags or 257 not in tags or 273 not in tags:
        raise ValueError("DNG is missing its width, height or strip tag")
    w, h = tags[256][0], tags[257][0]
    strip = tags[273][0]
    if w <= 0 or h <= 0 or strip + w * h * 2 > len(b):
        raise ValueError("strip runs past the end of the file")
    img = np.frombuffer(b, dtype="<u2", count=w * h, offset=strip).reshape(h, w)
    return tags, img
