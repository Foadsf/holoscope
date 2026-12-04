# G-TOPO-DFF-1, third round of checks: measured focus, and coverage against contrast (plan, written before anything below is computed)

Two existing pairs, both on one build each and both off the phone: the first pair (`tdffa`, `tdffb`, about 18:00) and the fresh pair of G-TOPO-DFF-1b (`tdffc`, `tdffd`, 20:34–20:47). On the cells reported in both stacks (valid, with a single dominant peak in each), the RMS height difference is 0.690 mm on the first pair and 0.571 mm on the fresh pair; the limit is 0.49 mm. G-TOPO-DFF-1's and G-TOPO-DFF-1b's verdicts do not change, whatever this finds. A method version that uses measured focus would be scored only on a new fresh pair.

## Check 1: does the lens's landing jitter make the scatter?

Round 1 measured the landing from focus breathing: each slice's magnification against the stack's reference slice (`scale_measured`), about 0.0064 per diopter, with registration noise σ_m ≈ 3.1e-5 (about 0.005 D). Within each stack the breathing scatters about a straight line by 0.016–0.018 D, and at z ≈ 123 mm, Δz ≈ z² · ΔD makes 0.02 D about 0.3 mm.

- **Measured focus per slice (version J, jitter only).** For each stack, fit scale_measured = k · f + c over its 51 slices, with f the requested diopter. The measured diopter is D_i = (s_i − c) / k. A stack's mean landing stays its mean request, so this corrects the slice-to-slice jitter and not an offset between stacks. If a stack's D_i are not monotonic, the check is not run on that pair, and that is reported.
- **Version J+O, reported beside it, not scored.** J with stack b shifted by the cross-stack landing offset, the median of (m_i − 1) / k over slices. Here m_i is stack b's slice magnification against stack a's (round 1's check 1, recomputed for the fresh pair).
- **DFF rerun.** Each stack is rerun through the core with D_i in place of the request. Everything else is held fixed: the same registration, parameters and images.
- **Cells.** The cells reported in both stacks of the run with the requested focus. This set is fixed, so old and new are paired cell by cell.
- **Prediction.** The scatter that landing jitter alone produces is σ_L, the RMS over the cells of the change in Δz that the measured focus makes: [z_b(meas) − z_b(req)] − [z_a(meas) − z_a(req)]. The prediction is reported before the outcome is looked at, together with what σ_L implies if landing were independent of everything else: RMS_new ≈ √(RMS_old² − σ_L²).
- **Outcome.** RMS_new, the RMS of Δz with measured focus over the same cells.

**Criteria, applied to each pair and stated for both:**

- **Landing is the floor** if RMS_new ≤ 0.49 mm on both pairs.
- **Landing contributes** if RMS_new ≤ RMS_old − 0.05 mm on both pairs, but not below 0.49 mm on both.
- **Ruled out** if RMS_new > RMS_old − 0.02 mm on both pairs, which includes a rise.
- **Otherwise inconclusive,** and each pair is reported.

## Check 2: does coverage track contrast? (a hypothesis until measured)

The single-peak share of the cells valid in both stacks fell from 42 % (first pair) to 20 % (fresh pair). The room is thought to have gone dark between them.

- **Lighting per stack,** recorded from the reports and images: torch state, exposure, ISO, and the luma's mean and 99th percentile in 8-bit DN (median over slices). Also each slice's reported focus against its request.
- **Contrast map per stack:** per cell, the focus curve's ln(peak / minimum), from the same focus curves the single-peak rule uses.
- **Criterion.**
  - The cells valid in each stack are binned by contrast, on the deciles of all four stacks' contrasts pooled.
  - **Coverage tracks contrast** if the fresh pair's median contrast is below the first pair's in both stacks, and the median over bins of the absolute difference in single-peak share between the pairs (each pair's share is the mean of its two stacks') is at most 10 percentage points.
  - **Contrast does not explain the drop** if that median exceeds 10 points.
  - Bins with fewer than 200 cells in either pair are left out and counted.

Nothing here is tuned; each check runs once on each pair.
