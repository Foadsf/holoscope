# G-TOPO-TWIN-4 on the torch-only rig (TWIN ONLY, sim3d_twin), 2026-12-04

**Held-out verdict, by part:**

- **(2) Depth edges: pass** on every seed: recall 1.000, precision 0.989–0.996, sign 1.000 on the gate's scope. The mirrored-position control flips every sign.
- **(3) Shadow height: per-start median bias within T_s** on every seed (+0.015 to +0.026 mm against 0.081 mm). The gate asks for the test per segment; that statistic is not computed, so part (3) is not claimed as a pass.
- **(1) Ratio, (4) photometric stereo and (5) highlight sweep: UNMEASURED** on this hardware. There is one rear source, it cannot be dimmed, and part (5) also needs handheld motion. See `docs/gates/TOPO.md`, "This phone's rear sources".

These are rendered scenes, not phone measurements.

## Order of work

1. **fb45d49:** the lead's decision on one rear source, recorded in TOPO.md.
2. **e433652 (20:24):** the torch-only addendum, written before any held-out render.
3. **Tuning on seeds 0–1:**
   - start threshold 7 (precision 0.995 and 0.995, against 0.889 and 0.915 at 5);
   - plateau truth for part (3), the gate's "rendered step";
   - a mirrored-position sign control.
4. **Freeze, 94d33f2 (20:28).**
5. **Held-out seeds 40–43 and control seed 50,** rendered after the freeze (20:28–20:35) with the torch alone at the placeholder (8, 0, 0) mm plus ambient. Scored once, with the code unchanged since the freeze.

## Results

| Seed | Recall | Precision | Sign (gate scope) | Starts in scope / matched (excluded) | Sign, every matched start | Height bias, plateau truth (T_s) | Within T_s, per start | Height bias, old start-pixel truth |
|---|---|---|---|---|---|---|---|---|
| 40 | 1.000 | 0.996 | 1.000 | 675 / 927 (27 %) | 0.893 | +0.016 mm (0.081) | 0.74 | +0.085 mm |
| 41 | 1.000 | 0.990 | 1.000 | 669 / 921 (27 %) | 0.890 | +0.025 mm (0.081) | 0.72 | +0.089 mm |
| 42 | 1.000 | 0.989 | 1.000 | 670 / 921 (27 %) | 0.894 | +0.015 mm (0.081) | 0.75 | +0.085 mm |
| 43 | 1.000 | 0.994 | 1.000 | 667 / 921 (28 %) | 0.893 | +0.026 mm (0.081) | 0.72 | +0.098 mm |
| Control 50, told the mirrored position | 1.000 | 0.992 | **0.000** | 665 / 912 (27 %) | 0.112 | — | — | — |

- **The gate's scope leaves out 27–28 % of matched starts** on every seed. They lie on edges along which the torch casts no shadow of 0.1 px; over every matched start the sign is 0.89.
- **The control meets its criterion,** fixed in e433652: the sign flips on 100 % of starts in scope, against at least 90 %. Told the mirrored position, the height estimate keeps the same |b| and does not change. It is not a height control.
- **Per start, 72–75 % of shadow heights lie within T_s of the plateau step.** The medians pass. Whether the gate's per-segment test passes depends on how the edge is segmented, which the twin evaluator does not do yet.

## What changed against the two-source held-out runs

- **Precision:** at threshold 5 the false starts lay on printed ink, just above the threshold. At 7 they are gone, and recall is unchanged.
- **Height bias:** the old truth subtracted the start pixel's own height, which on the torch's mixed edge pixels understates the step. The plateau step removes most of the bias.
- **Sign:** one source, with the gate's scope applied, as in the method-A result of `../2026-12-04-depth-sign/`.

The two-source held-out results (seeds 10–13 and 20–23) stay as they were measured.

## Reproduce

```
PYTHONPATH=python:python/tools python -c "import numpy as np; from holoscope.topo import light_synth as S; from topo_light_twin4 import torch_rig; rng=np.random.default_rng(SEED); b=S.make_bench(rng, gap_mm=(0.0, 0.3)); r=S.render(b, torch_rig(), rng, ss=3); np.savez_compressed('torch_SEED.npz', **r['frames'], z=r['z'], label=r['label'], ink=r['ink'], wall=r['wall'])"
PYTHONPATH=python python python/tools/topo_light_twin4.py OUT --torch held-out,SEED,torch_SEED.npz
PYTHONPATH=python python python/tools/topo_light_twin4.py OUT --torch --control control,SEED,torch_SEED.npz
```
