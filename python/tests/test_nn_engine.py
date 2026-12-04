"""G-NN-DET-2: the numpy twin of the NN engine equals the native core bit for bit; model files round-trip and the
Python validator rejects what the C++ loader rejects."""
from __future__ import annotations

import os

import numpy as np
import pytest

from holoscope.nn import engine, hsnn

REQUIRE_NATIVE = os.environ.get("HOLOSCOPE_REQUIRE_NATIVE") == "1"


def native_or_skip():
    try:
        from holoscope.nn import native_nn
        native_nn._lib()
        return native_nn
    except Exception as e:  # noqa: BLE001
        if REQUIRE_NATIVE:
            raise
        pytest.skip(f"native core unavailable: {e}")


def rand_conv(rng, src, dst, cin, cout, k, relu, wmax, sh_lo, sh_hi) -> hsnn.Layer:
    w = rng.integers(-wmax, wmax + 1, size=(cout, cin, k, k)).astype(np.int8)
    l1 = np.abs(w.astype(np.int64)).reshape(cout, -1).sum(1)
    room = np.minimum(2**31 - 1 - l1 * 32768, 1_000_000)
    bias = (rng.integers(-2**31, 2**31, size=cout) % (2 * room + 1) - room).astype(np.int32)
    mult = (2**30 + rng.integers(0, 2**30, size=cout)).astype(np.int32)
    shift = rng.integers(sh_lo, sh_hi + 1, size=cout).astype(np.uint8)
    return hsnn.Layer(hsnn.CONV, src, dst, cin, cout, k, relu, w=w, bias=bias, mult=mult, shift=shift)


def models(seed: int = 3) -> list[hsnn.Model]:
    rng = np.random.default_rng(seed)
    a = hsnn.Model(4, 4, num_slots=4, out_slot=3, in_scale=1 / 1023, out_scale=1 / 1023)
    a.layers = [rand_conv(rng, 0, 1, 4, 16, 3, True, 40, 36, 39), rand_conv(rng, 1, 2, 16, 16, 3, True, 30, 36, 39),
                rand_conv(rng, 2, 1, 16, 4, 3, False, 30, 37, 40),
                hsnn.Layer(hsnn.ADD, 0, 3, 4, 4, 1, src1=1, m0=1, m1=1, add_shift=0)]
    b = hsnn.Model(3, 3, num_slots=3, out_slot=2)
    b.layers = [rand_conv(rng, 0, 1, 3, 8, 1, False, 127, 33, 36), rand_conv(rng, 1, 2, 8, 8, 3, True, 60, 36, 38),
                rand_conv(rng, 2, 1, 8, 3, 3, False, 60, 36, 38),
                hsnn.Layer(hsnn.ADD, 1, 2, 3, 3, 1, src1=0, m0=3, m1=-5, add_shift=2)]
    c = hsnn.Model(2, 1, num_slots=3, out_slot=1)
    big = rand_conv(rng, 1, 2, 64, 2, 3, False, 127, 32, 62)
    big.w = np.where(big.w >= 0, 113, -113).astype(np.int8)
    big.bias[:] = 2**31 - 1 - 65088 * 32768
    big.mult[:] = 2**31 - 1
    big.shift[:] = [62, 46]
    c.layers = [rand_conv(rng, 0, 1, 2, 64, 1, False, 127, 32, 34), big, rand_conv(rng, 2, 1, 2, 1, 3, False, 127, 40, 40)]
    return [a, b, c]


def rand_input(rng, c, h, w, full_range: bool) -> np.ndarray:
    if full_range:
        return rng.integers(-32768, 32768, size=(c, h, w)).astype(np.int16)
    yy, xx = np.mgrid[:h, :w]
    base = ((xx * 37 + yy * 23) % 4000 - 2000)[None]
    return (base + rng.integers(-300, 301, size=(c, h, w))).astype(np.int16)


def test_round_trip_and_rejections():
    for m in models():
        data = hsnn.serialize(m)
        back = hsnn.parse(data)
        assert hsnn.serialize(back) == data
        assert back.radius() == m.radius()
        bad = bytearray(data)
        bad[len(bad) // 2] ^= 0x40
        with pytest.raises(hsnn.ModelError):
            hsnn.parse(bytes(bad))
        with pytest.raises(hsnn.ModelError):
            hsnn.parse(data[:-8])
    m = models()[2]
    m.layers[1].bias[0] += 1
    with pytest.raises(hsnn.ModelError, match="overflow"):
        hsnn.validate(m)


def test_twin_equals_native_bit_for_bit():
    native_nn = native_or_skip()
    rng = np.random.default_rng(5)
    total = 0
    for mi, m in enumerate(models()):
        nm = native_nn.NativeModel(hsnn.serialize(m))
        assert (nm.in_channels, nm.out_channels, nm.radius, nm.macs_per_pixel) == (
            m.in_channels, m.out_channels, m.radius(), m.macs_per_pixel())
        for h, w in [(1, 1), (9, 17), (48, 64), (77, 129)]:
            for full in (False, True):
                x = rand_input(rng, m.in_channels, h, w, full)
                twin = engine.run(m, x)
                for threads, tile in [(1, 0), (4, 7), (8, 64)]:
                    got = nm.run(x, threads=threads, tile=tile)
                    assert np.array_equal(twin, got), f"model {mi} {h}x{w} threads {threads} tile {tile}"
                    total += got.size
        if mi != 2:  # model 2's first layer saturates by design
            live = np.count_nonzero((twin != 0) & (twin != 32767) & (twin != -32768))
            assert live * 5 >= twin.size
    assert total > 100_000


def test_native_rejects_overflowing_model():
    native_nn = native_or_skip()
    m = models()[2]
    data = bytearray(hsnn.serialize(m))
    # Raise the bias past the overflow bound in the file itself (bypassing the Python validator), fix the CRC.
    import struct
    import zlib
    off = data.find(struct.pack("<i", 2**31 - 1 - 65088 * 32768))
    assert off > 0
    data[off:off + 4] = struct.pack("<i", 2**31 - 65088 * 32768)
    data[-4:] = struct.pack("<I", zlib.crc32(bytes(data[:-4])) & 0xFFFFFFFF)
    with pytest.raises(ValueError):
        native_nn.NativeModel(bytes(data))
    with pytest.raises(hsnn.ModelError, match="overflow"):
        hsnn.parse(bytes(data))


def test_negative_control_detects_one_value():
    m = models()[0]
    x = rand_input(np.random.default_rng(1), 4, 20, 20, False)
    y = engine.run(m, x)
    y2 = y.copy()
    y2[0, 10, 10] ^= 1
    assert not np.array_equal(y, y2)
