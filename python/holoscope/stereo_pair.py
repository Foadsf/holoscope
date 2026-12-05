"""Wide | tele pair frames from the camera bridge's stereo mode (ported from holoscan-core
``python/holoscan_core/stereo.py``, PR #9: pair header, halves, pair selection; the ChArUco rig calibration stays
there until wide | tele stereo is ported).

android-instruments' camera shim (``persist.instruments.camera.bridge_mode=stereo``) makes framework camera 2
deliver, in each YUV frame, the wide camera's centre crop in the left half and the telephoto's in the right half,
both from the same dual-mode frame pair. The first 64 bytes of luma row 0 carry a pair header (little-endian):
magic "ISTR", version 1, seq, flags (bit 0 wide fresh, bit 1 tele fresh), wide_ts, tele_ts, process_ts (ns,
CLOCK_BOOTTIME), u16 wide_w, wide_h, tele_w, tele_h, wide_x, wide_y, tele_x, tele_y, half_w, half_h, and the
FNV-1a 32 of bytes 0-59. Crop origins are in each camera's own frame.
"""
from __future__ import annotations

import struct
from dataclasses import asdict, dataclass

import numpy as np
MAGIC, VERSION, HEADER_BYTES = 0x52545349, 1, 64
FLAG_WIDE_FRESH, FLAG_TELE_FRESH = 1, 2
_PAIR = struct.Struct("<IIIIqqq10H")  # the 60 checked bytes; the check value follows
assert _PAIR.size == 60


def fnv1a32(data: bytes) -> int:
    h = 0x811C9DC5
    for b in data:
        h = ((h ^ b) * 0x01000193) & 0xFFFFFFFF
    return h


@dataclass
class PairHeader:
    seq: int
    flags: int
    wide_ts: int
    tele_ts: int
    process_ts: int
    wide_w: int
    wide_h: int
    tele_w: int
    tele_h: int
    wide_x: int
    wide_y: int
    tele_x: int
    tele_y: int
    half_w: int
    half_h: int

    @property
    def offset_us(self) -> float:
        return (self.tele_ts - self.wide_ts) / 1000.0

    def encode(self) -> bytes:
        body = _PAIR.pack(MAGIC, VERSION, *asdict(self).values())
        return body + struct.pack("<I", fnv1a32(body))


def decode_pair_header(row0) -> PairHeader | None:
    """The pair header at the start of luma row 0 (bytes or a uint8 array), or None if absent or corrupt."""
    b = bytes(np.asarray(row0, np.uint8).ravel()[:HEADER_BYTES]) if not isinstance(row0, (bytes, bytearray)) \
        else bytes(row0[:HEADER_BYTES])
    if len(b) < HEADER_BYTES:
        return None
    v = _PAIR.unpack_from(b, 0)
    if v[0] != MAGIC or v[1] != VERSION or struct.unpack_from("<I", b, 60)[0] != fnv1a32(b[:60]):
        return None
    return PairHeader(*v[2:])


def split_halves(img: np.ndarray, h: PairHeader) -> tuple[np.ndarray, np.ndarray]:
    """Wide (left) and tele (right) halves, each half_h x half_w, in the halves' own pixel frames.

    Row 0 of the left half carries the header, so it is replaced by row 1 (a one-row edge, never a corner).
    """
    if img.shape[1] < 2 * h.half_w or img.shape[0] < h.half_h:
        raise ValueError(f"frame {img.shape[1]}x{img.shape[0]} smaller than two {h.half_w}x{h.half_h} halves")
    wide = img[:h.half_h, :h.half_w].copy()
    wide[0] = wide[1]
    tele = img[:h.half_h, h.half_w:2 * h.half_w].copy()
    return wide, tele


def half_intrinsics(cam: dict, crop_x: int, crop_y: int, half_w: int, half_h: int) -> dict:
    """A profile camera (its full stream) as seen through a crop with origin (crop_x, crop_y)."""
    out = dict(cam)
    out.update(width=half_w, height=half_h, cx=cam["cx"] - crop_x, cy=cam["cy"] - crop_y)
    return out


def K_of(cam: dict) -> tuple[np.ndarray, np.ndarray]:
    K = np.array([[cam["fx"], 0, cam["cx"]], [0, cam["fy"], cam["cy"]], [0, 0, 1.0]])
    return K, np.array((cam.get("dist") or [0.0] * 5)[:5], float)


@dataclass
class PairSelection:
    accepted: list[int]       # frame indices
    no_header: int
    stale: int                # a camera did not deliver a new image for this pair
    offset: int               # |tele_ts - wide_ts| above the limit
    seq_gaps: int             # pairs the shim composed that never reached the recording
    offsets_us: list[float]   # every decoded frame, in frame order


def select_pairs(headers: list[PairHeader | None], max_offset_us: float = 500.0) -> PairSelection:
    """Frames usable as synchronous pairs: valid header, both images fresh, |tele_ts - wide_ts| within the limit."""
    acc, nh, st, off, gaps, offs = [], 0, 0, 0, 0, []
    prev_seq = None
    for i, h in enumerate(headers):
        if h is None:
            nh += 1
            continue
        offs.append(h.offset_us)
        if prev_seq is not None and h.seq > prev_seq + 1:
            gaps += h.seq - prev_seq - 1
        prev_seq = h.seq
        if (h.flags & (FLAG_WIDE_FRESH | FLAG_TELE_FRESH)) != (FLAG_WIDE_FRESH | FLAG_TELE_FRESH):
            st += 1
        elif abs(h.offset_us) > max_offset_us:
            off += 1
        else:
            acc.append(i)
    return PairSelection(acc, nh, st, off, gaps, offs)
