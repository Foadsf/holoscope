"""NV21 -> RGB (the app's photo path) against a numpy reference, and the core's PNG writer read back losslessly with
its scale and metadata, for 8- and 16-bit, grey and RGB, and sizes that cross the 256-row compression bands.
"""
import os

import numpy as np
import pytest

from holoscope.pngio import read_png

try:
    from holoscope import native
    native.lib()
    HAVE = True
except Exception:  # noqa: BLE001
    HAVE = False

pytestmark = pytest.mark.skipif(not HAVE and os.environ.get("HOLOSCOPE_REQUIRE_NATIVE") != "1",
                                reason="native library not built")


def nv21_reference(y, vu, w, h):
    Y = y.astype(np.int64) << 10
    V = np.repeat(np.repeat(vu[:, 0::2].astype(np.int64) - 128, 2, 0), 2, 1)[:h, :w]
    U = np.repeat(np.repeat(vu[:, 1::2].astype(np.int64) - 128, 2, 0), 2, 1)[:h, :w]
    r = (Y + 1436 * V + 512) >> 10
    g = (Y - 352 * U - 731 * V + 512) >> 10
    b = (Y + 1815 * U + 512) >> 10
    return np.clip(np.stack([r, g, b], -1), 0, 255).astype(np.uint8)


@pytest.mark.parametrize("w,h", [(7, 5), (64, 48), (33, 301)])
def test_nv21_to_rgb(w, h):
    rng = np.random.default_rng(w * h)
    y = rng.integers(0, 256, (h, w), dtype=np.uint8)
    cw, chh = (w + 1) // 2, (h + 1) // 2
    vu = rng.integers(0, 256, (chh, 2 * cw), dtype=np.uint8)
    got = native.nv21_to_rgb(y.tobytes() + vu.tobytes(), w, h)
    assert np.array_equal(got, nv21_reference(y, vu, w, h))
    # grey chroma keeps grey
    vu[:] = 128
    g = native.nv21_to_rgb(y.tobytes() + vu.tobytes(), w, h)
    assert np.array_equal(g[..., 0], y) and np.array_equal(g[..., 2], y)


@pytest.mark.parametrize("shape,dtype", [((5, 7), np.uint8), ((300, 41, 3), np.uint8), ((513, 9), np.uint16),
                                         ((260, 6, 3), np.uint16)])
def test_png_round_trip(tmp_path, shape, dtype):
    rng = np.random.default_rng(1)
    img = rng.integers(0, np.iinfo(dtype).max + 1, shape, dtype=dtype)
    p = tmp_path / "x.png"
    native.write_png(p, img, pixels_per_metre=32094.0, text={"holoscope": '{"um_per_px":31.16}', "Software": "t"})
    back, ppm, text = read_png(p)
    assert back.dtype == dtype and np.array_equal(back, img)
    assert ppm == 32094.0
    assert text == {"holoscope": '{"um_per_px":31.16}', "Software": "t"}


def test_png_bytes_do_not_depend_on_threads(tmp_path):
    img = np.random.default_rng(2).integers(0, 256, (700, 50, 3), dtype=np.uint8)
    outs = []
    for t in (1, 3, 8):
        native.set_threads(t)
        p = tmp_path / f"t{t}.png"
        native.write_png(p, img)
        outs.append(p.read_bytes())
    native.set_threads(4)
    assert outs[0] == outs[1] == outs[2]


@pytest.mark.parametrize("filt", [0, 1, 2, 3, 4])
@pytest.mark.parametrize("ch,depth", [(1, 8), (3, 8), (1, 16)])
def test_read_png_every_filter_type(tmp_path, filt, ch, depth):
    """Issue #101: read_png handled filters 0-2 only; libpng's adaptive filtering (Android's Bitmap.compress) uses
    Average (3) and Paeth (4) too. Each row is encoded with the given filter by the reference PNG rules."""
    import struct
    import zlib
    rng = np.random.default_rng(filt)
    h, w = 5, 7
    dt = np.uint16 if depth == 16 else np.uint8
    img = rng.integers(0, 2 ** depth, size=(h, w, ch) if ch == 3 else (h, w), dtype=dt)
    rows = (img.astype(">u2") if depth == 16 else img).reshape(h, -1).view(np.uint8).reshape(h, -1).astype(np.int32)
    bpp = ch * depth // 8
    out = b""
    prev = np.zeros(rows.shape[1], np.int32)
    for r in rows:
        left = np.concatenate([np.zeros(bpp, np.int32), r[:-bpp]])
        ul = np.concatenate([np.zeros(bpp, np.int32), prev[:-bpp]])
        if filt == 0:
            f = r
        elif filt == 1:
            f = r - left
        elif filt == 2:
            f = r - prev
        elif filt == 3:
            f = r - (left + prev) // 2
        else:
            p = left + prev - ul
            pa, pb, pc = np.abs(p - left), np.abs(p - prev), np.abs(p - ul)
            f = r - np.where((pa <= pb) & (pa <= pc), left, np.where(pb <= pc, prev, ul))
        out += bytes([filt]) + bytes((f & 0xFF).astype(np.uint8))
        prev = r

    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)
    png = (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, depth, 2 if ch == 3 else 0, 0, 0, 0))
           + chunk(b"IDAT", zlib.compress(out)) + chunk(b"IEND", b""))
    p = tmp_path / "f.png"
    p.write_bytes(png)
    got, _, _ = read_png(p)
    assert np.array_equal(got, img)
