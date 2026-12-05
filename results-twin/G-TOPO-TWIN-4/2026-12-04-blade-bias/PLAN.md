# Why the blade's shadow height reads high: plan (TWIN ONLY), written before any render below

On held-out seeds 44–47 the blade's one segment read above its truth on every seed: +0.041, +0.047, +0.039 and +0.011 mm, and +0.086 mm on no-ink control 51, against T_s 0.087 mm (`../2026-12-04-segments/`). The card's segments read −0.004 to +0.034 mm. This plan separates three candidates with one render per candidate. Nothing here is scored against the gate, no evaluator or detector code changes, and no held-out seed is used.

## Seeds

Tuning seeds only. Seeds 0 and 1 are the existing tuning seeds. Seeds 2–9 are added here as tuning seeds: they are used for this diagnosis only and are never rendered as held-out. The bias on seeds 0 and 1 alone (+0.012 and +0.002 mm) is too small to separate anything on two seeds.

## Renders

Every render uses the torch-only rig and the frozen evaluator (df51c12). Each variant changes one factor from the baseline and leaves every random draw unchanged: the texture, slopes and noise come from the same seed.

| Variant | Change from the baseline | Candidate it tests |
|---|---|---|
| V0 baseline | none (`make_bench(rng, gap_mm=(0.0, 0.3))`, `render(..., ss=3)`) | — |
| V1 no tilt | `gap_mm=(0.15, 0.15)`: the same mean gap, constant along the edge | the blade's tilt against the plateau truth |
| V2 no gap | `gap_mm=(0.0, 0.0)`: the blade lies on the card, no tilt | the gap (light under the blade) against the plateau truth |
| V3 matte blade | `metal_gloss=0`: the blade keeps its albedo, no specular lobe | the blade's gloss |
| V4 paper-bright blade | `metal_diffuse=0.75` (the paper's mean albedo), gloss unchanged | edge-pixel mixing: the edge pixel mixes the dark blade with the shadowed paper |

## Measure

- **Per render:** the blade segment's height − truth (`shadow_height_per_segment`, the segment at x > 200 px), and the mean over the card's segments as a control.
- **Per variant:** the paired change against V0, seed by seed. Its mean is m, with SE = SD / √10.

## Criteria (fixed now)

1. **The bias must reproduce first.** The mean V0 blade difference b over seeds 0–9 must exceed 3 SE. If it does not, the bias does not reproduce on the tuning seeds; that is reported, and no candidate is implicated.
2. **Implicated:** the change moves the blade difference toward zero by at least half of b (m ≤ −b/2) and |m| > 3 SE.
3. **Ruled out:** |m| < 3 SE, or |m| < b/4.
4. **Otherwise inconclusive.** More than one candidate may be implicated.
5. **Control:** for V3 and V4, which change only the blade's material, the card's mean difference must move by less than 3 SE of its paired change. If it moves more, that variant's render changed more than the blade, and it is reported as confounded.

The results are reported as measured, null results included. Whatever this finds, a fix would be a new evaluator or detector version, frozen and then scored on fresh held-out seeds. It does not change the PASS of seeds 44–47.
