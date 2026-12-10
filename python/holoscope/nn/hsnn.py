"""HSNN model files: the Python twin of core/src/nn_model.cpp (format: docs/NN_FORMAT.md).

parse(serialize(m)) round-trips, and serialize() writes the same bytes as the C++ serialize_model for the same model.
validate() applies the same structural checks and the same overflow proof as the C++ loader.
"""
from __future__ import annotations

import struct
import zlib
from dataclasses import dataclass, field

import numpy as np

FORMAT_VERSION = 1
MAX_SLOTS = 16
MAX_CHANNELS = 64
CONV, ADD = 1, 2


@dataclass
class Layer:
    type: int
    src0: int
    dst: int
    cin: int
    cout: int
    k: int = 3
    relu: bool = False
    src1: int = 0
    w: np.ndarray | None = None      # int8 [cout, cin, k, k]
    bias: np.ndarray | None = None   # int32 [cout]
    mult: np.ndarray | None = None   # int32 [cout]
    shift: np.ndarray | None = None  # uint8 [cout]
    m0: int = 1
    m1: int = 1
    add_shift: int = 0


@dataclass
class Model:
    in_channels: int
    out_channels: int
    num_slots: int = 2
    out_slot: int = 1
    in_scale: float = 1.0
    out_scale: float = 1.0
    layers: list[Layer] = field(default_factory=list)

    def radius(self) -> int:
        depth = [0] * self.num_slots
        for ly in self.layers:
            d = depth[ly.src0]
            if ly.type == ADD:
                d = max(d, depth[ly.src1])
            if ly.type == CONV:
                d += (ly.k - 1) // 2
            depth[ly.dst] = d
        return depth[self.out_slot]

    def macs_per_pixel(self) -> int:
        return sum(ly.cin * ly.cout * ly.k * ly.k for ly in self.layers if ly.type == CONV)


class ModelError(ValueError):
    pass


def validate(m: Model) -> None:
    """Raises ModelError for exactly the models the C++ validate_model rejects."""
    if not (1 <= m.in_channels <= MAX_CHANNELS and 1 <= m.out_channels <= MAX_CHANNELS):
        raise ModelError("channel count out of range")
    if not (2 <= m.num_slots <= MAX_SLOTS and 1 <= m.out_slot < m.num_slots):
        raise ModelError("slot count out of range")
    if not m.layers:
        raise ModelError("model has no layers")
    ch = [0] * m.num_slots
    ch[0] = m.in_channels
    for i, ly in enumerate(m.layers):
        at = f"layer {i}: "
        ok = lambda s: 0 <= s < m.num_slots  # noqa: E731
        if not ok(ly.src0) or not ok(ly.dst):
            raise ModelError(at + "slot out of range")
        if ly.dst == 0:
            raise ModelError(at + "slot 0 (the input) is read-only")
        if ch[ly.src0] == 0:
            raise ModelError(at + "reads an unwritten slot")
        if ly.type == CONV:
            if ly.k not in (1, 3):
                raise ModelError(at + "kernel size must be 1 or 3")
            if not (1 <= ly.cin <= MAX_CHANNELS and 1 <= ly.cout <= MAX_CHANNELS):
                raise ModelError(at + "channel count out of range")
            if ch[ly.src0] != ly.cin:
                raise ModelError(at + "input channels do not match its slot")
            if ly.dst == ly.src0:
                raise ModelError(at + "a convolution cannot run in place")
            if (ly.w is None or ly.bias is None or ly.mult is None or ly.shift is None
                    or ly.w.shape != (ly.cout, ly.cin, ly.k, ly.k) or ly.bias.shape != (ly.cout,)
                    or ly.mult.shape != (ly.cout,) or ly.shift.shape != (ly.cout,)):
                raise ModelError(at + "parameter sizes do not match")
            if (ly.mult < 0).any():
                raise ModelError(at + "negative multiplier")
            if ((ly.shift < 32) | (ly.shift > 62)).any():
                raise ModelError(at + "shift out of [32, 62]")
            l1 = np.abs(ly.w.astype(np.int64)).reshape(ly.cout, -1).sum(axis=1)
            if (l1 * 32768 + np.abs(ly.bias.astype(np.int64)) > 2147483647).any():
                raise ModelError(at + "accumulator can overflow int32")
            ch[ly.dst] = ly.cout
        elif ly.type == ADD:
            if not ok(ly.src1):
                raise ModelError(at + "slot out of range")
            c = ch[ly.src0]
            if ch[ly.src1] != c or ly.cin != c or ly.cout != c:
                raise ModelError(at + "add inputs must have equal channel counts")
            if abs(ly.m0) > 16384 or abs(ly.m1) > 16384:
                raise ModelError(at + "add multiplier out of range")
            if not 0 <= ly.add_shift <= 30:
                raise ModelError(at + "add shift out of [0, 30]")
            ch[ly.dst] = c
        else:
            raise ModelError(at + "unknown layer type")
    if ch[m.out_slot] != m.out_channels:
        raise ModelError("output slot does not hold out_channels channels")


def _pad4(b: bytearray) -> None:
    while len(b) % 4:
        b.append(0)


def serialize(m: Model) -> bytes:
    validate(m)
    b = bytearray(b"HSNN")
    b += struct.pack("<I4i2fI", FORMAT_VERSION, m.in_channels, m.out_channels, m.num_slots, m.out_slot,
                     m.in_scale, m.out_scale, len(m.layers))
    for ly in m.layers:
        b += struct.pack("<I", ly.type)
        if ly.type == CONV:
            b += struct.pack("<5iI", ly.src0, ly.dst, ly.cin, ly.cout, ly.k, 1 if ly.relu else 0)
            b += ly.w.astype(np.int8).tobytes()
            _pad4(b)
            b += ly.bias.astype("<i4").tobytes() + ly.mult.astype("<i4").tobytes()
            b += ly.shift.astype(np.uint8).tobytes()
            _pad4(b)
        else:
            b += struct.pack("<7i", ly.src0, ly.src1, ly.dst, ly.cin, ly.m0, ly.m1, ly.add_shift)
    b += struct.pack("<I", zlib.crc32(bytes(b)) & 0xFFFFFFFF)
    return bytes(b)


def parse(data: bytes) -> Model:
    if len(data) < 40 or data[:4] != b"HSNN":
        raise ModelError("not an HSNN model")
    if zlib.crc32(data[:-4]) & 0xFFFFFFFF != struct.unpack("<I", data[-4:])[0]:
        raise ModelError("CRC mismatch")
    body = memoryview(data)[:-4]
    pos = 4

    def take(fmt: str):
        nonlocal pos
        n = struct.calcsize(fmt)
        if pos + n > len(body):
            raise ModelError("truncated model")
        v = struct.unpack_from(fmt, body, pos)
        pos += n
        return v

    def arr(dtype, count: int) -> np.ndarray:
        nonlocal pos
        n = np.dtype(dtype).itemsize * count
        if pos + n > len(body):
            raise ModelError("truncated model")
        a = np.frombuffer(body, dtype=dtype, count=count, offset=pos).copy()
        pos += n
        return a

    def align() -> None:
        nonlocal pos
        pos += (4 - pos % 4) % 4

    ver, ic, oc, ns, os_, isc, osc, nl = take("<I4i2fI")
    if ver != FORMAT_VERSION:
        raise ModelError("unsupported model version")
    if nl == 0 or nl > 256:
        raise ModelError("bad header")
    m = Model(ic, oc, ns, os_, isc, osc)
    for _ in range(nl):
        (t,) = take("<I")
        if t == CONV:
            src, dst, cin, cout, k, relu = take("<5iI")
            if not (1 <= cin <= MAX_CHANNELS and 1 <= cout <= MAX_CHANNELS and k in (1, 3)):
                raise ModelError("bad conv layer header")
            w = arr(np.int8, cout * cin * k * k).reshape(cout, cin, k, k)
            align()
            bias, mult = arr("<i4", cout).astype(np.int32), arr("<i4", cout).astype(np.int32)
            shift = arr(np.uint8, cout)
            align()
            m.layers.append(Layer(CONV, src, dst, cin, cout, k, bool(relu), w=w, bias=bias, mult=mult, shift=shift))
        elif t == ADD:
            s0, s1, dst, c, m0, m1, sh = take("<7i")
            m.layers.append(Layer(ADD, s0, dst, c, c, 1, False, src1=s1, m0=m0, m1=m1, add_shift=sh))
        else:
            raise ModelError("unknown layer type")
    if pos != len(body):
        raise ModelError("trailing bytes in model")
    validate(m)
    return m
