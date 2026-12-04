# G-TOPO-TWIN-4, edge sign: method A on the gate's scope and method B from depth (TWIN ONLY, sim3d_twin), 2026-12-04

**Held-out verdict: FAIL**, but no longer on method A's sign. Method B fails the gate's negative control and cannot pass part (2).

- **Sign passes** on every held-out seed with both methods, scored on the gate's scope: method A 0.999–1.000, method B 0.984–0.999. Only method A's counts: method B fails the gate's swapped-source control (below). **The scope leaves out a large share of the matched starts: 21–22 % of the HR LED's and 27–28 % of the flash's on every seed.** Those starts lie on edges along which that source casts no shadow of 0.1 px; over every matched start the sign is 0.83 (method A).
- **Precision fails** on 2 of 4 seeds (0.8997 and 0.890, against 0.9). This stands as measured, whatever the sign result.
- **The flash's shadow height fails** on all 4 seeds (bias +0.084 to +0.100 mm, against T_s 0.075–0.077 mm).
- Photometric stereo (part 4) and the highlight sweep (part 5) are not implemented.

These are rendered scenes, not phone measurements.

## What changed, and in what order

1. **Gate addendum, e30a51f (18:38).** Method B takes each start's sign from a depth map instead of from the shadow's side, comparing the median height of depth cells in a band on the source side with a band on the far side; a difference under 3 standard errors keeps method A's sign. The depth inputs are error models with parameters from measurements:
   - **DFF:** 4 px cells, each the 13 × 13 px window mean. σ = 0.051 D per stack, from G-TOPO-DFF-1. 11 % of cells take a different peak, offset by up to ±2 D. 6 % of cells are reported.
   - **MV:** 16 px cell medians, σ = 0.0068 mm (TWIN-2's largest planarity RMS), 98.5 % of cells reported.
   - **Control:** the swapped-source control's sources go on opposite sides of the lens.
2. **Tuning on seeds 0–1** found that the evaluator scored sign outside the gate's scope. It counted every matched start. The gate scores sign only "on edges whose predicted shadow is at least 0.1 px". The wrong starts all lie on blade edges nearly parallel to that source's direction. Along that direction the uphill component is about 0, so the sign is undefined. My earlier explanation, overhangs, was wrong (corrected in `../2026-12-04-bench/README.md`). The evaluator now scores each source's starts on edges where that source predicts a shadow of at least 0.1 px. The old figure is kept as `sign_all`.
3. **Freeze, 11e8939 (18:58):** method B, the depth models and the evaluator.
4. **Rendering and scoring.** Seeds 20–23 and control seed 30 were rendered after the freeze (19:01–19:09) and scored once with the code at 11e8939, unchanged. Seeds 10–13 were not re-scored.

## Held-out seeds 20–23

The scene is `make_bench(rng, gap_mm=(0.0, 0.3))`, with sources at (8, 0, 0) mm (flash) and (14, 3, 0) mm (HR LED). Both positions are placeholders until G-LIGHT-3.

| Seed | Recall | Precision | Sign A | Sign B-mv | Sign B-dff | Sign A, every matched start | Ratio | Flash bias (mm) | HR LED bias (mm) |
|---|---|---|---|---|---|---|---|---|---|
| 20 | 1.000 | **0.8997** | 0.999 | 0.998 | 0.993 | 0.835 | 0.041 | **+0.084** | −0.003 |
| 21 | 1.000 | 0.920 | 0.999 | 0.998 | 0.994 | 0.834 | 0.036 | **+0.086** | −0.002 |
| 22 | 0.999 | **0.890** | 1.000 | 0.991 | 0.999 | 0.826 | 0.037 | **+0.100** | +0.006 |
| 23 | 1.000 | 0.902 | 0.999 | 0.984 | 0.993 | 0.831 | 0.037 | **+0.085** | +0.010 |

- Sign is scored over about 1600 starts per seed.
- Gates: recall and precision ≥ 0.9, sign ≥ 0.95, ratio ≤ 0.1. T_s is 0.075–0.077 mm for the flash and 0.054 mm for the HR LED. Bold marks a failure.
- Recall, precision, ratio and the shadow heights do not depend on the sign method.

On tuning seeds 0–1: method A 0.999/0.999, B-mv 0.997/0.998, B-dff 0.998/0.999, with precision 0.911/0.934.

- **Method B adds nothing over method A here.** On the gate's scope, method A is already right on 999 of 1000 starts.
  - MV decides about 60 % of starts and is slightly worse (down to 0.984). Its 16 px cells straddle the edge, while the truth is the local slope at the start.
  - DFF decides only 33–101 of about 2300 starts, which is what its measured error (0.5 mm per cell, 6 % coverage) allows.
  - The method stays available for real scenes in which the shadow side does mislead, but these held-out renders contain no such case.
- **Precision is the detection problem left.** It is 0.890–0.920 held-out against 0.911–0.934 on tuning, with no change to detection since 7f39100.
- **The flash's shadow-height bias** is +0.084 to +0.100 mm on every seed. The HR LED is unbiased.

## Swapped-source control (control rig, seed 30, rendered after the freeze)

The control rig places the sources at (8, 0, 0) mm and (−14, −3, 0) mm, on opposite sides of the lens. The detector is told each source at the other's position.

| | Recall | Precision | Sign A | Sign B-mv | Flash height bias | HR LED height bias |
|---|---|---|---|---|---|---|
| Told the true positions (baseline) | 1.000 | 0.832 | 1.000 | — | +0.102 mm | +0.023 mm |
| Swapped | 1.000 | 0.832 | **0.000** | 0.951 | +0.224 mm | +0.263 mm |

- **Method A meets its control criterion:** every sign flips (fixed in e30a51f: at least 90 %).
- **Method B FAILS the gate's negative control, so it cannot pass part (2) of TWIN-4 on this gate.** The gate (335d7ea, 15:16, before both freezes) says: "swapping the two sources' positions flips every edge sign and fails (2)". With the positions swapped, method B's sign is 0.951, not flipped. The method B addendum (e30a51f) had also set a weaker criterion for method B: that the control "must fail (2) through detection". That is met (precision 0.832), but it does not replace the gate's own control. It would not discriminate anyway, because precision is 0.832 on the same render with the true positions too. Method B's sign passing on the held-out seeds therefore does not count toward the gate. Only method A's does (method A meets the control: every sign flips). This is consistent with the finding above that method B adds nothing over method A here.
- **Observation, not a pass: the shadow heights move.**
  - Flash: from +0.102 to +0.224 mm.
  - HR LED: from +0.023 to +0.263 mm.
  - At the true positions T_s is 0.075 and 0.054 mm.
- **Criterion for the next fresh control,** written now (TOPO.md, method B addendum): for every source, the median shadow-height bias with swapped positions must differ from the true-position bias on the same render by more than 3 · T_s. Seed 30 would not meet it. The HR LED moves by 0.240 mm against 0.162 mm, but the flash moves only 0.122 mm against 0.225 mm. It is recorded here for the next fresh control seed, not scored on this one.

## The sign scope: where it comes from, what it is computed from, and what it leaves out

- **Source of the scope.** The gate's sentence, part (2) of G-TOPO-TWIN-4: "depth edges reach recall and precision of at least 0.9 with the sign right on at least 95 % of matched edge length, on edges whose predicted shadow is at least 0.1 px". Commit 3492771 introduced it (335d7ea after the rebase onto main; authored 15:16 on 2026-12-04, "light-based shape gates … before any run"). That commit is an ancestor of the method-A freeze 7f39100 (17:56) and so predates #23's held-out run; on main it arrived with #23's squash, 5654b03. The scope is the gate as written. What changed is that the evaluator now applies it to sign as well as to recall. Until 11e8939 it applied it to recall only.
- **How "predicted shadow" is computed** (`topo_light_eval.evaluate`, `pred_k`): only from the rendered truth and the true source positions. For each low-side truth edge pixel next to a higher pixel, it is f_px · (b · step direction) · Δz / z0². Δz is the truth height step, and b is the true source position, also in the swapped-source control. It never uses the detector's output or the positions the detector was told.
- **Starts per source, held-out seeds 20–23, method A.** Starts in scope / matched; excluded share; sign on scope / sign over every matched start:

| Seed | Flash: in scope / matched (excluded) | Flash: sign / sign_all | HR LED: in scope / matched (excluded) | HR LED: sign / sign_all |
|---|---|---|---|---|
| 20 | 682 / 936 (27 %) | 1.000 / 0.896 | 927 / 1179 (21 %) | 0.998 / 0.785 |
| 21 | 686 / 936 (27 %) | 1.000 / 0.893 | 932 / 1186 (21 %) | 0.999 / 0.787 |
| 22 | 680 / 943 (28 %) | 1.000 / 0.885 | 922 / 1185 (22 %) | 1.000 / 0.779 |
| 23 | 674 / 921 (27 %) | 1.000 / 0.886 | 929 / 1177 (21 %) | 0.998 / 0.788 |

The per-method figures (B-mv, B-dff) are in each JSON under `depth_edges.sign_per_source`. On the scope they range from 0.972 (B-mv, HR LED, seed 23) to 1.000. On the control render the scope leaves out 27 % (flash) and 58 % (HR LED) of matched starts. The per-source breakdown was added to the evaluator after scoring, as reporting only. A re-run of every JSON reproduced each aggregate score and shadow height exactly.

## Files

`result_<split>_seed<N>_<A|B-mv|B-dff>.json`: one per render and method (written by `python/tools/topo_light_twin4.py`; the control with `--control`).

## Reproduce

```
PYTHONPATH=python python -c "import numpy as np; from holoscope.topo import light_synth as S; rng=np.random.default_rng(SEED); b=S.make_bench(rng, gap_mm=(0.0, 0.3)); r=S.render(b, S.Rig(), rng, ss=3); np.savez_compressed('light_SEED.npz', **r['frames'], z=r['z'], label=r['label'], ink=r['ink'], wall=r['wall'])"
PYTHONPATH=python python python/tools/topo_light_twin4.py OUT held-out,SEED,light_SEED.npz held-out,SEED,light_SEED.npz,mv,100+SEED held-out,SEED,light_SEED.npz,dff,100+SEED
```

For the control, render with `topo_light_twin4.control_rig()` in place of `S.Rig()` and score with `--control`.
