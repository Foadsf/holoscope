"""Minimal PNG reader (non-interlaced, 8/16-bit grey or RGB) used by the gate tools and tests to read the app's files
without third-party packages. Returns the pixels, the pHYs scale and the text chunks.
"""
from __future__ import annotations

import struct
import zlib
from pathlib import Path

import numpy as np


def _split1(data: bytes, what: str) -> tuple[bytes, bytes]:
    parts = data.split(b"\0", 1)
    if len(parts) != 2:
        raise ValueError(f"malformed {what} chunk")
    return parts[0], parts[1]


def read_png(path: str | Path) -> tuple[np.ndarray, float | None, dict[str, str]]:
    b = Path(path).read_bytes()
    if b[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("not a PNG")
    o, idat, text, ppm = 8, b"", {}, None
    w = h = depth = ctype = 0
    seen_ihdr = False
    while o < len(b):
        if o + 8 > len(b):
            raise ValueError("truncated chunk header")
        (n,) = struct.unpack_from(">I", b, o)
        if o + 8 + n + 4 > len(b):
            raise ValueError("truncated chunk")
        typ, data = b[o + 4:o + 8], b[o + 8:o + 8 + n]
        if zlib.crc32(b[o + 4:o + 8 + n]) != struct.unpack_from(">I", b, o + 8 + n)[0]:
            raise ValueError(f"CRC mismatch in {typ!r}")
        if typ == b"IHDR":
            if len(data) != 13:
                raise ValueError("short IHDR")
            w, h, depth, ctype, _c, _f, interlace = struct.unpack(">IIBBBBB", data)
            if interlace or ctype not in (0, 2) or depth not in (8, 16):
                raise ValueError("unsupported PNG flavour")
            seen_ihdr = True
        elif typ == b"IDAT":
            if not seen_ihdr:
                raise ValueError("IDAT before IHDR")
            idat += data
        elif typ == b"pHYs":
            if len(data) != 9:
                raise ValueError("short pHYs")
            px, py, unit = struct.unpack(">IIB", data)
            ppm = float(px) if unit == 1 else None
        elif typ == b"iTXt":
            parts = data.split(b"\0", 1)
            if len(parts) != 2:
                raise ValueError("malformed iTXt chunk")
            k, rest = parts
            if len(rest) < 2:
                raise ValueError("malformed iTXt chunk")
            # compression flag, method, language\0, translated keyword\0, text
            _flag, _meth = rest[0], rest[1]
            rest = rest[2:]
            _lang, rest = _split1(rest, "iTXt")
            _tk, txt = _split1(rest, "iTXt")
            text[k.decode()] = txt.decode()
        elif typ == b"tEXt":
            parts = data.split(b"\0", 1)
            if len(parts) != 2:
                raise ValueError("malformed tEXt chunk")
            k, v = parts
            text[k.decode("latin-1")] = v.decode("latin-1")
        elif typ == b"IEND":
            break
        o += 12 + n
    if not seen_ihdr or w <= 0 or h <= 0:
        raise ValueError("missing IHDR")
    ch = 3 if ctype == 2 else 1
    bpp = ch * depth // 8
    try:
        raw = np.frombuffer(zlib.decompress(idat), dtype=np.uint8)
    except zlib.error as e:
        raise ValueError(f"corrupt IDAT data: {e}") from e
    if raw.size != h * (w * bpp + 1):
        raise ValueError("IDAT data does not match the IHDR size")
    stride = w * bpp
    raw = raw.reshape(h, stride + 1)
    out = np.zeros((h, stride), dtype=np.uint8)
    prev = np.zeros(stride, dtype=np.int32)
    for y in range(h):
        f, line = raw[y, 0], raw[y, 1:].astype(np.int32)
        if f == 0:
            cur = line
        elif f == 2:
            cur = (line + prev) & 0xFF
        elif f == 1:
            cur = line.copy()
            for i in range(bpp, stride):
                cur[i] = (cur[i] + cur[i - bpp]) & 0xFF
        elif f in (3, 4):  # Average, Paeth: each pixel depends on the one decoded left of it
            cur = line.copy()
            zero = np.zeros(bpp, dtype=np.int32)
            for x in range(0, stride, bpp):
                a = cur[x - bpp:x] if x else zero
                up = prev[x:x + bpp]
                if f == 3:
                    pred = (a + up) >> 1
                else:
                    c = prev[x - bpp:x] if x else zero
                    p = a + up - c
                    pa, pb, pc = np.abs(p - a), np.abs(p - up), np.abs(p - c)
                    pred = np.where((pa <= pb) & (pa <= pc), a, np.where(pb <= pc, up, c))
                cur[x:x + bpp] = (cur[x:x + bpp] + pred) & 0xFF
        else:
            raise ValueError(f"filter {f} not supported by this reader")
        out[y] = cur
        prev = cur
    if depth == 16:
        img = out.view(">u2").astype(np.uint16).reshape(h, w, ch)
    else:
        img = out.reshape(h, w, ch)
    return (img[:, :, 0] if ch == 1 else img), ppm, text
