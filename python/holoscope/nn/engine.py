"""numpy twin of the deterministic NN engine (core/src/nn_cpu.cpp, core/vulkan/nn_conv.comp).

Same integer arithmetic: int16 activations, int8 weights, exact accumulation (int64 here, proven to fit int32 by
the loader), requantisation y = clamp16(floor((acc * mult + 2^(shift-1)) / 2^shift)), optional ReLU. Must equal the
native core bit for bit (gate G-NN-DET-2, python/tests/test_nn_engine.py). Tensors are (C, H, W) int16.
"""
from __future__ import annotations

import numpy as np

from .hsnn import ADD, CONV, Model, validate


def requantize(acc: np.ndarray, mult: np.ndarray, shift: np.ndarray, relu: bool) -> np.ndarray:
    """acc: (C, H, W) int64 within int32; mult, shift: (C,). Returns int16."""
    if acc.size and (acc.max() > 2**31 - 1 or acc.min() < -(2**31)):
        raise OverflowError("accumulator left int32; the model failed its overflow proof")
    m = mult.astype(np.int64)[:, None, None]
    s = shift.astype(np.int64)[:, None, None]
    v = np.right_shift(acc * m + np.left_shift(np.int64(1), s - 1), s)  # arithmetic shift: floor
    if relu:
        v = np.maximum(v, 0)
    return np.clip(v, -32768, 32767).astype(np.int16)


def conv(x: np.ndarray, w: np.ndarray, bias: np.ndarray, mult: np.ndarray, shift: np.ndarray, relu: bool) -> np.ndarray:
    cout, cin, k, _ = w.shape
    _, h, wd = x.shape
    r = (k - 1) // 2
    xp = np.pad(x.astype(np.int64), ((0, 0), (r, r), (r, r)))
    acc = np.broadcast_to(bias.astype(np.int64)[:, None, None], (cout, h, wd)).copy()
    w64 = w.astype(np.int64)
    for ky in range(k):
        for kx in range(k):
            patch = xp[:, ky:ky + h, kx:kx + wd].reshape(cin, -1)
            acc += (w64[:, :, ky, kx] @ patch).reshape(cout, h, wd)
    return requantize(acc, mult, shift, relu)


def add(a: np.ndarray, b: np.ndarray, m0: int, m1: int, shift: int) -> np.ndarray:
    s = a.astype(np.int64) * m0 + b.astype(np.int64) * m1
    if shift > 0:
        s += 1 << (shift - 1)
    return np.clip(np.right_shift(s, shift), -32768, 32767).astype(np.int16)


def run(m: Model, x: np.ndarray) -> np.ndarray:
    """Runs the model on x (in_channels, H, W) int16 and returns (out_channels, H, W) int16."""
    validate(m)
    x = np.asarray(x)
    if x.dtype != np.int16 or x.ndim != 3 or x.shape[0] != m.in_channels:
        raise ValueError(f"input must be int16 of shape ({m.in_channels}, H, W)")
    slots: list[np.ndarray | None] = [None] * m.num_slots
    slots[0] = x
    for ly in m.layers:
        if ly.type == CONV:
            slots[ly.dst] = conv(slots[ly.src0], ly.w, ly.bias, ly.mult, ly.shift, ly.relu)
        elif ly.type == ADD:
            slots[ly.dst] = add(slots[ly.src0], slots[ly.src1], ly.m0, ly.m1, ly.add_shift)
    return slots[m.out_slot]
