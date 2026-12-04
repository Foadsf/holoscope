# G-TOPO-TWIN-4, light methods on the rendered bench (TWIN ONLY, sim3d_twin), 2026-12-04

**Held-out verdict: FAIL.** Depth-edge sign as first scored fails on every seed (0.83 against 0.95), but it was scored outside the gate's scope (see the correction under (2)). Depth-edge precision fails on two of the four held-out seeds. The flash's shadow height is biased by more than T_s. Photometric stereo (part 4) and the highlight sweep (part 5) are not implemented yet. These are rendered scenes, not phone measurements.

Protocol: the detector (`python/holoscope/topo/light.py`), the renderer and the evaluator (`python/tools/topo_light_eval.py`) were tuned on seeds 0 and 1 only, then frozen in the commit "topo: freeze the light depth-edge detector" (7f39100 at 17:56 CET; after the rebase onto main its three files are byte-identical in ae9e051). Seeds 10–13 were rendered after that commit, scored once, and nothing was changed after scoring. Tuning and held-out numbers are kept apart below.

Scene: `make_bench(rng, gap_mm=(0.0, 0.3))`. The card has thickness, bow, paper texture, and printed marks with relief and their own gloss. A rigid blade stands off it, with a gap rising from 0 to 0.3 mm along the blade. The two sources are the flash at (8, 0, 0) mm and the heart-rate LED at (14, 3, 0) mm from the lens. Both positions are placeholders until hs-capture reports measured ones (G-LIGHT-3). Rendering uses jittered 3 × 3 supersampling with 16 noise averages.

| Split | Seed | Recall | Precision | Sign | Ratio suppression | Flash height bias (mm) | HR LED height bias (mm) |
|---|---|---|---|---|---|---|---|
| tuning | 0 | 1.000 | 0.911 | 0.833 | 0.039 | +0.090 | +0.014 |
| tuning | 1 | 1.000 | 0.934 | 0.833 | 0.039 | +0.085 | −0.010 |
| held-out | 10 | 0.999 | **0.895** | **0.835** | 0.040 | **+0.088** | +0.011 |
| held-out | 11 | 1.000 | 0.913 | **0.831** | 0.039 | **+0.093** | +0.003 |
| held-out | 12 | 0.999 | 0.921 | **0.837** | 0.036 | +0.074 | +0.004 |
| held-out | 13 | 1.000 | **0.864** | **0.835** | 0.038 | **+0.090** | +0.002 |

Gate thresholds: recall and precision at least 0.9, sign at least 0.95, ratio suppression at most 0.1, height within T_s. T_s is 0.077 mm for the flash and 0.054 mm for the HR LED. Bold marks a held-out failure.

- **(1) Ratio images: pass**, 0.036–0.040 on held-out seeds (gate 0.1). Measured over flat paper away from depth edges, ink against bare paper.
- **(2) Depth edges: fail.** Recall passes at 0.999–1.000. Precision is 0.864–0.921 on held-out seeds, lower than on tuning (0.911–0.934), with more detected pixels on the failing seeds (1566 and 1615 against 1497–1540). Sign is 0.83 on every seed. **Correction (later the same day, see `../2026-12-04-depth-sign/`):** that sign was counted over every matched start, not over the gate's scope (edges whose predicted shadow from that source is at least 0.1 px). The wrong starts all lie on blade edges nearly parallel to that source's direction, where the uphill component along the direction is about 0 and the sign is undefined. They are not overhangs, as this paragraph first said. On tuning seeds 0–1 the sign on the gate's scope is 0.999. Seeds 10–13 were not re-scored, so their sign figure on the gate's scope is unknown.
- **(3) Shadow height: fail for the flash.** Its median bias, +0.074 to +0.093 mm, exceeds T_s (0.077 mm) on three of the four held-out seeds. A median bias that large fails the gate's per-segment test however the edge is segmented. The HR LED is unbiased (within ±0.011 mm), with a per-start robust SD of 0.13–0.15 mm. These numbers are per start. The per-segment statistic, which is how the gate is written, has not been computed.
- **(4) Photometric stereo and (5) highlight sweep:** not implemented.
- **Negative controls** (tuning seeds only, at the freeze). Removing the sources gives 0 edge pixels. Mirroring the sources across the lens gives sign 0.17. Swapping the two sources gives sign 0.79. That still fails (2), but it does not flip every sign as the gate's control expects, because both placeholder sources sit on the same side of the lens. The control only discriminates once the sources are on different sides.

What it implies for the phone: the flash's height bias needs its cause found, for example its larger extent or its position, before G-TOPO-SHADOW-1 can use it.

Reproduce (each seed takes about 2 min to render):

```
PYTHONPATH=python python -c "import numpy as np; from holoscope.topo import light_synth as S; rng=np.random.default_rng(SEED); b=S.make_bench(rng, gap_mm=(0.0, 0.3)); r=S.render(b, S.Rig(), rng, ss=3); np.savez_compressed('light_SEED.npz', **r['frames'], z=r['z'], label=r['label'], ink=r['ink'], wall=r['wall'])"
PYTHONPATH=python python python/tools/topo_light_twin4.py results-twin/G-TOPO-TWIN-4/2026-12-04-bench held-out,SEED,light_SEED.npz
```
