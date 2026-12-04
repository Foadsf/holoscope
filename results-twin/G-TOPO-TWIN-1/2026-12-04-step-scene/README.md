# G-TOPO-TWIN-1 on the rendered step scene (twin, never a phone result)

Scene: a printed texture on a plane tilted 0.08 (4.6°) at 112 mm, with blocks raised 2.0 mm and 0.5 mm and a blank patch, rendered by `holoscope.topo.synth` (thin-lens pillbox defocus, focus breathing, shot and read noise, 8 bits). The estimator gets only the images and the focus distances, and corrects breathing with its own thin-lens model.

| Slices per DOF | Seeds | 2.0 mm step | 0.5 mm step | Flat RMS | Reported | σ scale | All-in-focus | Gate |
|---|---|---|---|---|---|---|---|---|
| 8 (20 slices) | 0–3 | 2.015–2.053 mm | 0.386–0.423 mm | 0.16 mm | 89–93 % | 1.40–1.46 | pass | **pass** |
| 5 (13 slices) | 0–3 | 1.515–1.630 mm | 0.577–0.620 mm | 0.13–0.15 mm | 77–78 % | 0.98–1.06 | pass | **fail** (reported < 80 %) |

Tolerances: steps max(10 %, 0.1 DOF = 0.54 mm at 112 mm); flat RMS ≤ 0.54 mm; reported ≥ 80 %; σ scale (robust sd of error/σ) in [0.5, 2.0]. The 0.5 mm step is inside 0.1 DOF, so the gate cannot tell it from flat; it is reported to show the bias.

What this says for the phone: stacks need about 8 slices per depth of field (0.06 D at 100 mm). At 5 the centroid window (±0.8 DOF = 4 slices) is too coarse: the curve is cut, fewer cells are reported, and the surviving ones are pulled toward the slices.
