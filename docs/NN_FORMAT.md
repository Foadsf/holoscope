# HSNN model file, version 1

The model format of the deterministic NN engine (`core/include/holoscope/nn.hpp`, `core/src/nn_model.cpp`; Python twin `python/holoscope/nn/hsnn.py`). All integers are little-endian. The engine is integer-only; the two scales in the header are informative, for callers that convert between real values and int16.

## Layout

| Field | Type | Meaning |
|---|---|---|
| magic | 4 bytes | `HSNN` |
| version | u32 | 1 |
| in_channels, out_channels | i32, i32 | 1–64 each |
| num_slots, out_slot | i32, i32 | tensor slots (2–16); slot 0 is the input, `out_slot` the output |
| in_scale, out_scale | f32, f32 | real value = int16 × scale |
| n_layers | u32 | 1–256 |
| layers | | see below, in execution order |
| crc32 | u32 | zlib CRC-32 of every byte before it |

**Conv layer:** u32 type = 1; i32 src, dst, cin, cout, k (1 or 3); u32 relu (0/1); i8 weights `[cout][cin][k][k]`; zero padding to a multiple of 4 bytes; i32 bias `[cout]`; i32 mult `[cout]`; u8 shift `[cout]`; padding to 4.

**Add layer:** u32 type = 2; i32 src0, src1, dst, channels, m0, m1, shift.

## Arithmetic

Activations are int16, weights int8, accumulators int32. A conv layer computes, for every output channel and pixel, `acc = bias + Σ w · x` over its k × k × cin window with zero padding at the image border, then `y = clamp(floor((acc · mult + 2^(shift−1)) / 2^shift), −32768, 32767)`, then `max(y, 0)` if relu is set (the clamp and the ReLU commute). The product is exact in 64 bits. An add layer computes `y = clamp(floor((a · m0 + b · m1 + r) / 2^shift))` with `r = 2^(shift−1)` for shift > 0, else 0.

## Validation (the loader rejects the model otherwise)

- Every slot is written before it is read, slot 0 is never written, a conv never writes its own input slot, and every layer's channel counts match its slots; `out_slot` holds `out_channels`.
- Conv: mult in [0, 2^31), shift in [32, 62], and for every output channel `Σ|w| · 32768 + |bias| < 2^31`, so no accumulator can overflow for any int16 input. Then `|acc · mult| < 2^62` and the rounding term keeps the 64-bit sum below 2^63.
- Add: |m0|, |m1| ≤ 2^14 and shift in [0, 30], so `|a · m0 + b · m1| ≤ 2^30`.

Because every sum is exact, the result does not depend on the order of the additions: the CPU path (any thread count, any tile size), the Vulkan path and the numpy twin agree bit for bit. Tiles carry a halo equal to the model's receptive radius (the sum of the conv radii along the deepest path), so a tiled result equals the whole-image result.

## Provenance

A shipped model file sits next to a `<name>.json` provenance record (gate G-NN-PROV-1 in [gates/NN.md](gates/NN.md)): file sha256, training code commit, training run link or log, seed, datasets and their licences.
