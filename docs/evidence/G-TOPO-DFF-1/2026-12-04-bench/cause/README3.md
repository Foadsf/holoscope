# G-TOPO-DFF-1, third round of checks: results

The checks and criteria were fixed in `PLAN3.md` (330e22c) before anything was computed. Analysed with `python/tools/topo_dff_cause.py --round3` on each pair (`cause3_first.json`, `cause3_fresh.json`), then `--combine3` (`contrast.json`). Off the phone; no new capture. G-TOPO-DFF-1's and G-TOPO-DFF-1b's FAILs stand.

| Check | Outcome under the plan |
|---|---|
| 1. Measured focus from breathing | **Not scored on the first pair** (its measured focus is not monotonic). On the fresh pair the scatter drops by 0.011 mm, which meets the plan's "ruled out" condition for that pair. The plan's verdict needs both pairs, so the formal outcome is **inconclusive**. |
| 2. Coverage against contrast | **Coverage tracks contrast**, as the criterion is written. The median difference within bins is 1.3 points, and contrast is lower in both fresh stacks. The highest-contrast bin is the exception (−36.5 points). |

## Check 1: measured focus

Each stack's breathing was fitted as a straight line against the requested focus. The fitted slope is 0.0064–0.0067 per diopter in all four stacks.

- **First pair: not run, as the plan says.** The measured diopters step backwards once in each stack: by 0.017 D at slice 24 of `tdffa` and by 0.008 D at slice 35 of `tdffb`. At those slices the lens landed 0.062 D and 0.049 D beyond its request. Steps are 0.06 D, so one late landing of about one step reverses the order. The core refuses a non-monotonic focus list. This is neither a pass nor a fail.
- **Fresh pair:** landing jitter is 0.013 D RMS in both stacks, and the measured focus is monotonic. The comparison uses the 2287 cells reported in both stacks with the requested focus, and all stay valid with the measured focus.

| Fresh pair, 2287 cells | Value |
|---|---|
| RMS Δz with the requested focus | 0.571 mm |
| Predicted landing-only scatter σ_L | **0.052 mm** |
| Implied RMS if landing were independent, √(0.571² − σ_L²) | 0.569 mm |
| RMS Δz with the measured focus (version J) | **0.561 mm** (−0.011 mm) |
| Correlation of Δz with the landing component | 0.25 |
| Version J+O (stack b also shifted by the cross-stack offset, +0.018 D; reported, not scored) | 0.623 mm |

- **Why the prediction is small.** A cell's depth is a weighted centroid over the slices around its peak, so the slices' landing errors average out. Landing jitter of 0.013 D per slice moves a cell by only 0.05 mm RMS, not the 0.2–0.35 mm that one slice's error would give.
- **What the data show.** Using measured focus removes almost exactly what the prediction allows. The 0.56 mm floor on this pair is not the lens actuator's slice-to-slice landing.
- **The offset between stacks makes it worse.** Shifting stack b by its measured landing offset raises the RMS to 0.623 mm. Round 1 found the same on the first pair: the breathing offset and the depth offset have opposite signs.
- **Reported focus equals requested** in every slice of all four stacks (within 5e-7 D). The HAL reports the request, not where the lens landed.

## Check 2: lighting and contrast

| Stack | Torch | Exposure | ISO | Luma mean (8-bit DN) | Luma p99 (DN) | Median contrast, ln(peak / min) | Single-peak share of valid cells |
|---|---|---|---|---|---|---|---|
| `tdffa` (first, about 18:00) | off | 20 ms | 160 | 124 | 227 | 0.73 | 28 % |
| `tdffb` (first) | off | 20 ms | 160 | 123 | 227 | 0.68 | 22 % |
| `tdffc` (fresh, 20:34) | off | 20 ms | 160 | 94 | 201 | 0.58 | 14 % |
| `tdffd` (fresh) | off | 20 ms | 160 | 94 | 201 | 0.58 | 13 % |

- **The scene got darker with the camera settings fixed.** The luma mean fell by 24 % and p99 from 227 to 201. The focus curves' contrast fell with it.
- **Within contrast bins the pairs agree.** In 8 of the 10 pooled deciles the single-peak share differs by at most 2.4 points, and the median absolute difference is 1.3 points.
- **The top decile (contrast > 1.34) is the exception:** the share is 70 % on the first pair against 34 % on the fresh one. The fresh pair also has far fewer cells there (4 % of valid cells against 17 %).
- **Post-hoc decomposition, not in the plan.** The mean per-stack share falls from 24.9 % to 13.3 %. Re-weighting by the fresh pair's contrast distribution with the first pair's within-bin shares gives 14.5 %, so the contrast shift accounts for about 90 % of the drop. Done the other way round (the first pair's distribution with the fresh pair's shares) it gives 18.6 %, about 54 %. Most of the rest is the top bin.
- **Denominators.** These shares are per stack. G-TOPO-DFF-1b's coverage (42 % and 20 %) counts cells single-peak in both stacks among cells valid in both, so the figures differ.

## What this leaves open

- **The 0.56 mm scatter:** registration (round 2), illumination flicker and geometry (round 1), and now per-slice landing are each ruled out or too small. Focus-measure noise on the curve, which σ's model underestimates by about 3.8 ×, remains untested as the cause.
- **Coverage:** it follows scene brightness. Each slice's report already records torch state, exposure and ISO, and `--round3` computes luma mean and p99 DN; every pair from here on reports them. Whether more light, or a longer exposure, restores coverage and lowers the scatter would take a new capture, which needs the lead's go-ahead.
