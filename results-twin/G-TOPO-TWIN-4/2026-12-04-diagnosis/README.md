# G-TOPO-TWIN-4: why precision and the flash shadow height fail (TWIN ONLY, tuning seeds 0–1), 2026-12-04

This is a diagnosis, not a score. Everything here uses tuning seeds 0 and 1 and two extra renders of seed 0 with the ink changed. No held-out seed was used, and nothing here changes the code, the evaluator or a verdict. Fixing either cause would need a gate addendum and a fresh held-out run.

## Precision (0.911 and 0.934 on tuning; fails on 2 of 4 held-out seeds)

False detections are detected pixels more than 2 px from any truth edge: 137 of 1540 (seed 0) and 101 of 1528 (seed 1).

- **They are not near-misses.** 88–92 % of them lie more than 40 px from any truth edge.
- **They sit on print.** They fall on the card (106 and 83) and the table (31 and 18), never on the blade. About 70 % are on ink pixels, and 93 % lie within 2 px of an ink boundary.
- **The print's relief is not the cause.** Its few µm cast a shadow of about 0.01 px, far below the detector's reach.

| Seed 0 render | Precision | Detected pixels |
|---|---|---|
| As rendered | 0.911 | 1540 |
| Ink gloss off (`ink_gloss=0`) | 0.911 | 1581 |
| No ink at all (`ink_level=-1`) | **0.979** | 1404 |

- **Cause: the ink's albedo boundaries,** not its gloss. Without ink, precision rises from 0.911 to 0.979. With the gloss switched off, nothing changes.
- **Likely mechanism (inference, not tested).** On a Lambertian surface q = (I_k − I0) / I0 is free of albedo. So the false dips probably come from the detector's paper floor, which models the unshadowed q as a function of each pixel's unlit brightness (`light.paper_floor`) and is wrong across a sharp albedo step.

## Flash shadow height (+0.08 to +0.10 mm on every seed; the HR LED is unbiased)

In the twin, the flash is rendered as a point at the same placeholder position (8, 0, 0) mm that the estimator uses. Its position, extent and reflector cannot cause a bias here; they matter only on the phone, where its position waits for G-LIGHT-3.

The bias is in how the evaluator measures the truth step. The evaluator's truth at a start is "the highest truth height within 3 px toward the source, minus the start pixel's own height".

- **Flash starts sit on mixed pixels.** Its shadow is narrow (about 0.4 px at 0.15 mm), so it begins inside the edge pixel itself. Such a pixel's rendered height is a mix of the two sides. 64–65 % of flash starts stand more than 0.02 mm above the low side's plateau, by a median of 0.067 mm. For the HR LED's wider shadows the median is 0.000 mm (34–39 % of starts).
- **That understates the truth.** Subtracting the mixed height understates the step by about that amount. The estimator measures the whole shadow, so it appears to overshoot.
- **Against the plateau step the bias disappears.** The plateau step is the highest height within 3 px toward the source minus the lowest within 3 px away from it, the "rendered step" the gate's part (3) names.

| Seed | Flash bias, evaluator truth | Flash bias, plateau truth (T_s) | HR LED bias, evaluator truth | HR LED bias, plateau truth (T_s) |
|---|---|---|---|---|
| 0 | +0.090 mm | **+0.027 mm** (0.081) | +0.014 mm | −0.011 mm (0.054) |
| 1 | +0.085 mm | **+0.014 mm** (0.081) | −0.010 mm | −0.023 mm (0.054) |

- Without ink the flash bias stays at +0.080 mm under the evaluator's truth, so it is not a print effect.
- The flash bias is therefore an evaluator artifact, and its source model is not involved in the twin. Correcting it means changing the evaluator's truth to the plateau step, frozen and scored on fresh seeds. The held-out failures stand as measured until then.

## Light sources on the phone (hs-capture, PR #29)

Only the torch is usable as a rear source on the SM-N950F; the heart-rate red and IR LEDs do not light for an app. The twin's second source (`hr_red`) has no counterpart on this phone. A single-source rig changes which parts of TWIN-4 can be measured on this phone:

- the two-source ratio of part 1;
- photometric stereo, part 4;
- the handheld highlight sweep, part 5.

That decision is the lead's.
