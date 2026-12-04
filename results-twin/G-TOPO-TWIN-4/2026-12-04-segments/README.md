# G-TOPO-TWIN-4 part (3) per segment, and recall without print (TWIN ONLY, sim3d_twin), 2026-12-04

**Held-out verdict:**

- **(3) Shadow height per segment: pass** on every held-out seed, 44–47. All 5 of 5 segments are within their T_s; the largest difference is +0.047 mm against 0.087 mm.
- **(2) Depth edges: pass** again on the same seeds: recall 0.998–1.000, precision 0.990–0.995, sign 1.000 on the gate's scope.
- **Recall without print: pass.** On no-ink control seed 51, recall is 1.000 (precision 0.999). Start threshold 7 does not buy its precision with recall.

These are rendered scenes on the torch-only rig, not phone measurements. Parts (1), (4) and (5) stay UNMEASURED on this hardware.

## Order of work

1. **The gap:** the torch-only run (`../2026-12-04-torch/`, seeds 40–43) scored part (3) per start only, because no segmentation had been written before its freeze. Seeds 40–43 are not rescored.
2. **df51c12 (21:14):** the per-segment addendum and the no-ink control written in `docs/gates/TOPO.md`, together with the evaluator that implements them, in one commit. It quotes part (3)'s sentence from 5654b03 (#23). Only tuning seeds 0 and 1 had been looked at (5 of 5 segments on both), and they tuned nothing. The segment length (100 px) comes from G-TOPO-SHADOW-1 and the 2 px matching from part (2); the 10-start minimum was set when the method was written.
3. **Renders, 21:16:** held-out seeds 44–47 and control seed 51 (no printed ink), all rendered after the freeze with the torch alone at the placeholder (8, 0, 0) mm plus ambient.
4. **Scored once,** with the code at df51c12. A first invocation stopped on an unexpanded path before loading any render and wrote nothing.

## Segments

Each seed gives five segments. Four lie along the card's edge away from the torch (truth 0.201 mm), and one along the blade's 6 mm edge (truth 0.255–0.260 mm, the blade plus gap). The blade's long edges run along the source direction, so they cast no 0.1 px shadow and are outside the gate's scope.

| Seed | Segments passing | Card segments: height − truth | Blade segment: height / truth / difference (T_s) | Starts per segment | Starts not in a segment |
|---|---|---|---|---|---|
| 44 | 5 / 5 | −0.001 to +0.020 mm | 0.301 / 0.260 / **+0.041** mm (0.087) | 120–124; blade 179 | 1 of 664 |
| 45 | 5 / 5 | +0.011 to +0.034 mm | 0.304 / 0.257 / **+0.047** mm (0.087) | 120–126; blade 186 | 1 of 675 |
| 46 | 5 / 5 | +0.006 to +0.028 mm | 0.296 / 0.257 / **+0.039** mm (0.087) | 119–122; blade 185 | 1 of 669 |
| 47 | 5 / 5 | −0.004 to +0.021 mm | 0.266 / 0.255 / **+0.011** mm (0.087) | 120–125; blade 187 | 0 of 675 |
| Control 51, no ink | 5 / 5 | +0.001 to +0.020 mm | 0.343 / 0.256 / **+0.086** mm (0.087) | 118–121; blade 185 | 0 of 664 |

- **The blade's segment is the tightest.** Its height reads high on every seed, by +0.011 to +0.047 mm on the held-out seeds. On the no-ink control it is +0.086 mm against T_s 0.087 mm, a margin of 0.001 mm. Seed 51 is a recall control, so its part (3) is information only, but the margin shows that part (3) on the blade is close to its limit.
- **Per start** (kept beside it): 71–78 % of starts are within T_s of the plateau step on the held-out seeds. With the old start-pixel truth the median bias would be +0.079 to +0.097 mm.
- **The blade gives one segment, not five.** G-TOPO-SHADOW-1 on the phone asks for at least 5 segments along the blade's long edge. With the torch at (8, 0, 0) mm that edge casts no shadow; the phone check needs the blade turned across the torch's direction, or the torch position G-LIGHT-3 measures.

## Recall without print (control seed 51)

The same bench and rig with no printed ink (ink level below every texture value; the paper's albedo texture and micro-slopes stay). Recall is 1.000 and precision 0.999, against 0.998–1.000 and 0.990–0.995 with ink. Threshold 7 loses no recall when the print is gone, so its precision gain on the held-out seeds comes from rejecting ink, not from missing edges.

## Reproduce

```
PYTHONPATH=python:python/tools python -c "import numpy as np; from holoscope.topo import light_synth as S; from topo_light_twin4 import torch_rig; rng=np.random.default_rng(SEED); b=S.make_bench(rng, gap_mm=(0.0, 0.3)); r=S.render(b, torch_rig(), rng, ss=3); np.savez_compressed('torch_SEED.npz', **r['frames'], z=r['z'], label=r['label'], ink=r['ink'], wall=r['wall'])"
# control 51: the same, with b.ink_level = -1.0 set before render
PYTHONPATH=python python python/tools/topo_light_twin4.py OUT --torch held-out,SEED,torch_SEED.npz control-noink,51,torch_51_noink.npz
```
