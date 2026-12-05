"""P5 look metric for Surface .bin maps (SRF1/SRF2, Java DataOutputStream, big-endian): share of measured cells with at
least 4 measured cells among their 8 neighbours. Usage: python srf_look.py <bin>..."""
import struct
import sys

import numpy as np


def load(path):
    b = open(path, "rb").read()
    magic, gw, gh, stride = struct.unpack(">iiii", b[:16])
    o = 16 + 1 + 4 + 4 + 4
    h = np.frombuffer(b[o:o + 4 * gw * gh], dtype=">f4").reshape(gh, gw)
    filled = np.zeros((gh, gw), bool)
    if magic == 0x53524632:
        filled = np.frombuffer(b[o + 4 * gw * gh:o + 5 * gw * gh], dtype=np.uint8).reshape(gh, gw).astype(bool)
    return h, filled


for p in sys.argv[1:]:
    h, filled = load(p)
    m = ~np.isnan(h) & ~filled
    pad = np.pad(m, 1)
    nb = sum(pad[1 + dy:1 + dy + m.shape[0], 1 + dx:1 + dx + m.shape[1]].astype(int)
             for dy in (-1, 0, 1) for dx in (-1, 0, 1) if dy or dx)
    patch = (m & (nb >= 4)).sum() / max(1, m.sum())
    print(f"{p.split(chr(92))[-1]}: grid {m.shape[1]}x{m.shape[0]} measured {m.mean():.4f} filled {filled.mean():.4f} "
          f"patch_share {patch:.4f}")
