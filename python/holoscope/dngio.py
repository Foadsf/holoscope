"""DNG writer, the Python twin of core/src/dng.cpp: the same inputs give the same bytes (python/tests/test_dng.py).

``DngMeta.nums``/``strs`` give the C ABI layout (hsp_write_dng); ``read_tags`` reads the first IFD back (the G-RAW
judge uses it).
"""
from __future__ import annotations

import math
import struct
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

I3 = [1.0, 0, 0, 0, 1.0, 0, 0, 0, 1.0]
CFA_DNG = {0: (0, 1, 1, 2), 1: (1, 0, 2, 1), 2: (1, 2, 0, 1), 3: (2, 1, 1, 0)}  # Android arrangement -> R0 G1 B2


@dataclass
class DngMeta:
    cfa: int = 0
    white_level: int = 1023
    black_level: list[float] = field(default_factory=lambda: [0.0] * 4)
    as_shot_neutral: list[float] = field(default_factory=lambda: [1.0] * 3)
    color_matrix1: list[float] = field(default_factory=lambda: list(I3))
    color_matrix2: list[float] = field(default_factory=lambda: list(I3))
    forward_matrix1: list[float] = field(default_factory=lambda: [0.0] * 9)
    forward_matrix2: list[float] = field(default_factory=lambda: [0.0] * 9)
    camera_calibration1: list[float] = field(default_factory=lambda: list(I3))
    camera_calibration2: list[float] = field(default_factory=lambda: list(I3))
    illuminant1: int = 21
    illuminant2: int = 0
    has_forward: bool = False
    orientation: int = 1
    exposure_s: float = 0.0
    f_number: float = 0.0
    focal_length_mm: float = 0.0
    iso: int = 0
    make: str = ""
    model: str = ""
    unique_model: str = ""
    software: str = ""
    description: str = ""

    def nums(self) -> list[float]:
        return [self.cfa, self.white_level, *self.black_level, *self.as_shot_neutral, *self.color_matrix1,
                *self.color_matrix2, *self.forward_matrix1, *self.forward_matrix2, *self.camera_calibration1,
                *self.camera_calibration2, self.illuminant1, self.illuminant2, 1.0 if self.has_forward else 0.0,
                self.orientation, self.exposure_s, self.f_number, self.focal_length_mm, self.iso]

    def strs(self) -> bytes:
        return b"".join(s.encode("utf-8") + b"\0" for s in (self.make, self.model, self.unique_model, self.software,
                                                            self.description))


def _rnd(v: float, den: float) -> int:
    return int(math.floor(v * den + 0.5))


def dng_bytes(raw: np.ndarray, m: DngMeta) -> bytes:
    """raw: H x W uint16 Bayer samples."""
    raw = np.ascontiguousarray(raw, dtype="<u2")
    h, w = raw.shape
    cfa = CFA_DNG[min(3, max(0, m.cfa))]
    entries: list[tuple[int, int, int, bytes]] = []

    def shorts(tag, *v):
        entries.append((tag, 3, len(v), b"".join(struct.pack("<H", x) for x in v)))

    def longs(tag, *v):
        entries.append((tag, 4, len(v), b"".join(struct.pack("<I", x) for x in v)))

    def bytes_(tag, *v):
        entries.append((tag, 1, len(v), bytes(v)))

    def ascii_(tag, s):
        b = s.encode("utf-8") + b"\0"
        entries.append((tag, 2, len(b), b))

    def rationals(tag, vals, den):
        out = b""
        for v in vals:
            num = min(max(0, _rnd(v, den)), 0xFFFFFFFF)
            out += struct.pack("<II", num, int(den))
        entries.append((tag, 5, len(vals), out))

    def srationals(tag, vals, den):
        out = b""
        for v in vals:
            num = min(max(-2 ** 31, _rnd(v, den)), 2 ** 31 - 1)
            out += struct.pack("<ii", num, int(den))
        entries.append((tag, 10, len(vals), out))

    image_bytes = w * h * 2
    longs(254, 0)
    longs(256, w)
    longs(257, h)
    shorts(258, 16)
    shorts(259, 1)
    shorts(262, 32803)
    if m.description:
        ascii_(270, m.description)
    ascii_(271, m.make)
    ascii_(272, m.model)
    longs(273, 0)
    shorts(274, m.orientation)
    shorts(277, 1)
    longs(278, h)
    longs(279, image_bytes)
    shorts(284, 1)
    ascii_(305, m.software)
    shorts(33421, 2, 2)
    bytes_(33422, *cfa)
    rationals(33434, [m.exposure_s], 1000000.0)
    rationals(33437, [m.f_number], 1000.0)
    shorts(34855, max(0, min(65535, int(m.iso))))
    rationals(37386, [m.focal_length_mm], 1000.0)
    bytes_(50706, 1, 4, 0, 0)
    bytes_(50707, 1, 1, 0, 0)
    ascii_(50708, m.unique_model or m.model)
    shorts(50713, 2, 2)
    rationals(50714, m.black_level, 1000.0)
    longs(50717, int(m.white_level))
    srationals(50721, m.color_matrix1, 10000.0)
    if m.illuminant2:
        srationals(50722, m.color_matrix2, 10000.0)
    srationals(50723, m.camera_calibration1, 10000.0)
    if m.illuminant2:
        srationals(50724, m.camera_calibration2, 10000.0)
    rationals(50728, m.as_shot_neutral, 1000000.0)
    shorts(50778, int(m.illuminant1))
    if m.illuminant2:
        shorts(50779, int(m.illuminant2))
    if m.has_forward:
        srationals(50964, m.forward_matrix1, 10000.0)
        if m.illuminant2:
            srationals(50965, m.forward_matrix2, 10000.0)

    ifd_off = 8
    extra_off = ifd_off + 2 + 12 * len(entries) + 4
    extra = b"".join(d + (b"\0" if len(d) % 2 else b"") for _, _, _, d in entries if len(d) > 4)
    strip_off = (extra_off + len(extra) + 15) & ~15
    out = bytearray(b"II*\0" + struct.pack("<I", ifd_off) + struct.pack("<H", len(entries)))
    cursor = extra_off
    for tag, typ, count, data in entries:
        if tag == 273:
            data = struct.pack("<I", strip_off)
        out += struct.pack("<HHI", tag, typ, count)
        if len(data) <= 4:
            out += data.ljust(4, b"\0")
        else:
            out += struct.pack("<I", cursor)
            cursor += len(data) + len(data) % 2
    out += struct.pack("<I", 0)
    out += extra
    out += b"\0" * (strip_off - len(out))
    out += raw.tobytes()
    return bytes(out)


def write_dng(path: str | Path, raw: np.ndarray, m: DngMeta) -> None:
    Path(path).write_bytes(dng_bytes(raw, m))


def raw_merge(frames: list[np.ndarray], shift: int = 4) -> np.ndarray:
    """(sum * 2^shift + n // 2) // n per pixel, as hsp_raw_merge."""
    n = len(frames)
    s = np.zeros(frames[0].shape, dtype=np.uint64)
    for f in frames:
        s += f.astype(np.uint64)
    return np.minimum(((s << np.uint64(shift)) + np.uint64(n // 2)) // np.uint64(n), 65535).astype(np.uint16)


_TYPES = {1: ("B", 1), 2: ("s", 1), 3: ("H", 2), 4: ("I", 4), 5: ("II", 8), 7: ("B", 1), 9: ("i", 4), 10: ("ii", 8)}


def read_tags(data: bytes) -> dict[int, list | str]:
    """The tags of the first IFD of a little-endian TIFF/DNG: numbers as a list (rationals as floats), ASCII as str."""
    if data[:4] != b"II*\0":
        raise ValueError("not a little-endian TIFF")
    ifd = struct.unpack_from("<I", data, 4)[0]
    n = struct.unpack_from("<H", data, ifd)[0]
    out: dict[int, list | str] = {}
    for i in range(n):
        tag, typ, count = struct.unpack_from("<HHI", data, ifd + 2 + 12 * i)
        if typ not in _TYPES:
            continue
        code, size = _TYPES[typ]
        at = ifd + 2 + 12 * i + 8
        if size * count > 4:
            at = struct.unpack_from("<I", data, at)[0]
        if typ == 2:
            out[tag] = data[at:at + count].split(b"\0", 1)[0].decode("utf-8", "replace")
        elif typ in (5, 10):
            v = struct.unpack_from("<" + code * count, data, at)
            out[tag] = [v[2 * k] / v[2 * k + 1] if v[2 * k + 1] else math.nan for k in range(count)]
        else:
            out[tag] = list(struct.unpack_from("<" + code * count, data, at))
    return out
