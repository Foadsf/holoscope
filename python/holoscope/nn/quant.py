"""Float network -> HSNN integer model (post-training quantisation), numpy only.

A network is a chain of 3x3/1x1 convolutions (ReLU between) whose output is added to (a subset of) its input
channels: y = x[:out] + f(x). Real values are int16 * scale. Weights are quantised per output channel to int8
(symmetric), biases to the accumulator scale, and each layer's requantisation multiplier/shift is the nearest
representable value of s_in * s_w / s_out. The residual branch's last convolution is given the input's scale, so the
add is exact (m0 = m1 = 1, shift 0).
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from . import hsnn


@dataclass
class FloatConv:
    w: np.ndarray     # (cout, cin, k, k) float
    b: np.ndarray     # (cout,) float
    relu: bool


def requant_params(real: float) -> tuple[int, int]:
    """(mult, shift) with mult < 2^31 and shift in [32, 62] closest to real = mult / 2^shift."""
    if not 0 < real < 0.5:
        raise ValueError(f"requantisation scale {real} outside (0, 0.5): choose a coarser output scale")
    shift = min(62, 31 + int(np.floor(-np.log2(real))))
    mult = int(round(real * 2.0 ** shift))
    if mult >= 2 ** 31:
        shift -= 1
        mult = int(round(real * 2.0 ** shift))
    if shift < 32:
        raise ValueError("requantisation scale too large")
    return mult, shift


def quantize_conv(fc: FloatConv, s_in: float, s_out: float, src: int, dst: int) -> hsnn.Layer:
    cout, cin, k, _ = fc.w.shape
    wmax = np.abs(fc.w).reshape(cout, -1).max(axis=1)
    s_w = np.where(wmax > 0, wmax / 127.0, 1.0)
    w_q = np.clip(np.round(fc.w / s_w[:, None, None, None]), -127, 127).astype(np.int8)
    b_q = np.round(fc.b / (s_in * s_w)).astype(np.int64)
    l1 = np.abs(w_q.astype(np.int64)).reshape(cout, -1).sum(1)
    room = 2 ** 31 - 1 - l1 * 32768
    if (room < 0).any() or (np.abs(b_q) > room).any():
        raise ValueError("layer cannot satisfy the overflow proof at these scales")
    mult, shift = zip(*(requant_params(float(s_in * s_w[c] / s_out)) for c in range(cout)))
    return hsnn.Layer(hsnn.CONV, src, dst, cin, cout, k, fc.relu, w=w_q, bias=b_q.astype(np.int32),
                      mult=np.array(mult, np.int32), shift=np.array(shift, np.uint8))


def build_residual_model(convs: list[FloatConv], in_scale: float, act_scales: list[float], out_channels: int) -> hsnn.Model:
    """convs: the residual branch, in order; act_scales: real-per-int scale of each hidden activation (one per conv
    except the last, whose output takes in_scale). Returns y = x[:out_channels] + branch(x) as an HSNN model.
    The input's first out_channels channels must be the ones the residual is added to."""
    if len(act_scales) != len(convs) - 1:
        raise ValueError("one activation scale per hidden layer")
    in_ch = convs[0].w.shape[1]
    m = hsnn.Model(in_ch, out_channels, num_slots=5, out_slot=4, in_scale=in_scale, out_scale=in_scale)
    scales = [in_scale] + list(act_scales) + [in_scale]
    src = 0
    for i, fc in enumerate(convs):
        dst = 1 if src != 1 else 2
        m.layers.append(quantize_conv(fc, scales[i], scales[i + 1], src, dst))
        src = dst
    if in_ch == out_channels:
        m.layers.append(hsnn.Layer(hsnn.ADD, 0, 4, out_channels, out_channels, 1, src1=src, m0=1, m1=1, add_shift=0))
    else:
        # Pick the first out_channels input channels with a 1x1 identity conv at the input scale, then add.
        ident = np.zeros((out_channels, in_ch, 1, 1))
        ident[np.arange(out_channels), np.arange(out_channels), 0, 0] = 1.0
        sel = 3
        # Weight 127 with requantisation 1/127 (31-bit multiplier): exact for every int16 input.
        m.layers.append(quantize_conv(FloatConv(ident, np.zeros(out_channels), False), in_scale, in_scale, 0, sel))
        m.layers.append(hsnn.Layer(hsnn.ADD, sel, 4, out_channels, out_channels, 1, src1=src, m0=1, m1=1,
                                   add_shift=0))
    hsnn.validate(m)
    return m
