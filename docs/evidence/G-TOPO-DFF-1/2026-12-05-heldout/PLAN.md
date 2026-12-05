# G-TOPO-DFF-1 on a held-out bench: predictions, thresholds and procedures (written before any reading on it)

The phone is being moved to a new bench on purpose. Every earlier position is training data: the first bench of 2026-12-04 (the first pair `tdffa`/`tdffb` and the fresh pair `tdffc`/`tdffd`) and the temporary position of 2026-12-05 (`tdffe1`/`tdfff1`, NOT MEASURED). The new bench is held out. This file is committed before the first frame on it, and nothing below is changed after any reading there. A prediction that misses is reported as a FAIL, with the numbers.

## What does not carry over

- **Focus range and probe focus:** found again by step 2 below. The old 7.0–10.0 D range and the 8.5 D exposure test focus are not used.
- **Drift and settling:** the old drift fit (lateral τ ≈ 8 min, a steady scale offset of 5–6e-4) is not used. Step 1 decides stability from probes on the new bench.
- **The 0.56 mm scatter** is not an expected value in millimetres. The predictions below are made in diopters, where the method's precision is set by the lens (DOF in diopters) rather than by the distance, and are converted with the new bench's own distance.
- **ROI:** G-TOPO-DFF-1b uses none. It is scored over every cell valid in both stacks, so no image region is chosen.
- **Kept as written, because they define the gate or the method, not the bench:** the DFF parameters (modified Laplacian, 13 × 13 box, stride 4, fit window ±0.8 DOF, chained ECC registration), the dominance rule, and G-TOPO-DFF-1b with its thresholds 30 %, 0.49 mm and 0.5–2.0. The gate's k = 3.80 was fitted on the first bench's first pair, so clause (c) on the new bench is itself a held-out test of k.

## Procedures (fixed now, in `python/tools/topo_heldout.py`)

Nothing touches the phone until the orchestrator relays that Foad has finished the move. Every hold:

- takes the phone lock and stays under 20 minutes;
- finds the installed app's sha256 equal to the display APK's, and records it (this session installs nothing);
- has a battery temperature below 40 °C;
- takes a screencap at its start and end;
- records the settings and releases with accelerometer rotation 1 and user rotation 0.

All captures use torch off, 20 ms and ISO 160, except pair B.

1. **Discovery sweep D0** (`tdisc0`): one photo per requested focus from 4.0 to 12.0 D in steps of 0.25 D, through `topo_stack.py`. Slices whose reported focus repeats or goes backwards (the lens's end stop) are dropped by `load_stack`. `topo_heldout.py range` gives the probe focus: the median depth of the valid cells, on the 0.06 D grid. D0 sets only the probe focus. If fewer than 1000 cells are valid, there is no scene in range, and the set is NOT MEASURED.
2. **Settling probes:** windows of 15 probes, one photo every 60 s at the probe focus (`tsetW-PP`), each window in one hold.
   - **Criterion,** from `topo_heldout.py settle` over the probes of the latest two windows:
     - the first probe to the last spans at least 28 min;
     - every probe registers to the first within **0.3 px** of shift (ECC similarity, as for pair A's averaging);
     - every probe's gravity vector is within **0.1°** of the first's.
   - **Why 0.3 px over 28 min:** pair A averages passes taken up to about 30 min apart under that same check. Scale is reported, not tested, because at a fixed request it mixes bench motion with focus landing.
   - **If a window fails,** the lock is released for at least 60 s and the next window runs. If the bench has not settled 3 h after the move was reported done, the set is NOT MEASURED, and that is reported.
3. **Range sweep D1** (`tdisc1`): taken right after settling, with the same sweep as D0. `topo_heldout.py range` sets the stack range:
   - from the 2nd percentile of the valid cells' depth − 0.5 D to the 98th + 0.5 D;
   - snapped down to the 0.06 D grid, with the step kept at 0.06 D;
   - if that is wider than 3.0 D, a 3.0 D window (51 slices) centred on the median.
   - z_bench = 1000 / median, in mm. 0.1 · DOF at z_bench is reported for the record; the gate stays 0.49 mm.
4. **The set,** at that range, in four holds 60 s apart. Stack 1's passes are `tdffi1`–`tdffi4` and stack 2's are `tdffj1`–`tdffj4`.
   - **Hold 1:** `tdffi1` and `tdffj1`. These are the baseline (N = 1) and also pass 1 of pair A.
   - **Hold 2:** `tdffi2`, `tdffj2` and `tdffi3`.
   - **Hold 3:** `tdffj3`, `tdffi4` and `tdffj4`.
   - **Hold 4 (pair B):** the exposure rule of `cause/PLAN4.md`, with its test photos (`tdffkx*`) at the range's middle request instead of 8.5 D. Then `tdffk` and `tdffl` with the torch on.
   - **Timing:** hold 1 starts within 30 min of the settling verdict. If any hold cannot start within 60 min of hold 1's start, the set stops, and every pair not finished is NOT MEASURED.
5. **Geometry per pair** (`topo_dff_cause.py --geometry`):
   - the gravity turn is at most 0.5° and each stack's middle slice is within 1 px of the pair's first stack;
   - pair A's passes are also within 0.3 px and 2e-4 of scale (`topo_stack_average.py`);
   - a pair that fails is NOT MEASURED.
6. **Scoring:**
   - Each pair goes through `topo_phone.py --second` and then `topo_dff_cause.py --dff1b`, with the verdict on (a), (b) and (c).
   - **Pair A against the baseline:** `--round4-noise`, with the categories of `cause/PLAN4.md`.
   - **Pair B against the baseline:** `--light-vs-baseline`, with the categories of the PLAN4 addendum. Pair B's median contrast counts as above the baseline when each of its two stacks' medians is above the baseline's median pooled over both stacks.

## Predictions

The scored quantities are those of the gate: the RMS of the height difference over cells reported in both stacks, and the same in diopters, RMS_D = √mean((d₂ − d₁)²). On the training data, RMS_D was 0.0419 D on the first pair (0.690 mm, z about 127 mm) and about 0.037 D on the fresh pair (0.571 mm at about 124 mm). Each prediction is a hit if its measured value lies in the interval given.

| # | Quantity | Prediction | Interval | Why |
|---|---|---|---|---|
| P1 | Baseline RMS_D, the floor | 0.040 D | 0.028–0.055 D | Precision set by the DOF in diopters and the scene's texture, both of which carry over only roughly. |
| P2 | Baseline RMS in mm | 0.040 · z_bench² / 1000 | P1's interval in the same way | The conversion from P1. |
| P3 | Baseline clause (b) | FAIL if z_bench > 110.7 mm, PASS if z_bench < 110.7 mm | — | 0.49 mm = 0.040 D at 110.7 mm. |
| P4 | Baseline coverage (a) | 30 % | 10–50 % | 42 % and 20 % on the training pairs; coverage followed brightness and contrast, which the new bench sets afresh. |
| P5 | Baseline clause (c), normalised SD with k = 3.80 | 1.0 | 0.7–1.4 | 0.999 and 0.966 on the training pairs. A miss means k does not transfer. |
| P6 | Pair A, RMS₄ / RMS₁ | 0.80 | 0.65–0.95 | Averaging 4 frames halves the temporal image noise only. The curve noise exceeds the fit model's by 3.8 ×, and temporal noise is taken to be a minority of it. A ratio ≤ 0.6 (noise is the floor) is a miss. |
| P7 | Pair A, coverage₄ − coverage₁ | +3 points | 0 to +8 points | Follows P6. |
| P8 | Pair B, median contrast | above the baseline's in both stacks | yes/no | More light at an exposure capped below saturation raises the focus measure's peak over its floor. |
| P9 | Pair B, verdict of the PLAN4 addendum | link holds | the verdict | Coverage tracked contrast on the training bench. |
| P10 | Pair B, RMS_B / RMS_baseline | 0.90 | 0.70–1.05 | Higher contrast sharpens the peaks a little. The torch's glints and shading are a confound. |

Each pair also gets its G-TOPO-DFF-1b verdict, reported as a gate result separate from these predictions. A pair that is NOT MEASURED leaves its predictions untested, and that is reported.

## Limits of the claim

Results hold for this bench and these settings only. Two benches say nothing about the distances, scenes or lighting between or beyond them. Twin results are not used for any number here.
