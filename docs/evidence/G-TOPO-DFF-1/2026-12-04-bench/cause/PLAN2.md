# G-TOPO-DFF-1, second round of checks, fixed before any is computed

These checks run on the same failed pair (`tdffa`, `tdffb`) after the first round (`PLAN.md`, `README.md`). Each criterion below is committed before the check runs, and each result is reported, null or not. Nothing here is fitted to remove the unexplained common offset of the single-peak cells (−0.028 D, opposite in sign to the breathing offset). The DFF-1 FAIL stays on record. The new clause G-TOPO-DFF-1b (`docs/gates/TOPO.md`) is written in the same commit as this plan and is scored only on a fresh pair captured after it.

## 1. Direct registration of every slice to the reference

The analysis registers each slice through a chain of neighbour-to-neighbour ECC transforms. Within a stack the chained translation spans 1.6 px (a) and 2.0 px (b), so chain drift or per-slice lateral motion could blur the focus measure across cells.

- **Measure:** register each slice directly to the reference slice (25) with the same ECC (affine, 4× reduced luma). The reference is the template, the slice the input, and the scale and translation are expressed as in `register_chain`. A slice whose direct ECC fails or has a correlation below 0.9 keeps its chained transform, and the count of such slices is reported.
- **Then:** recompute both depth maps with `run_native` and these transforms, and recompute every cell's focus curve and the single-peak mask with the same rule as `PLAN.md` check 3.
- **Registration is a cause** if the RMS of Δz over cells valid and single-peak in both stacks is at most 0.49 mm with direct registration. It was 0.69 mm with the chain.
- **Also reported:** the same RMS over all valid cells; the fraction of jumps over 0.5 D; the single-peak fraction; the per-slice difference between direct and chained translations.

## 2. An empirical σ model, cross-validated

- **Data:** the first-round depths (chained registration, unchanged) and the single-peak cells D.
- **Split:** cells are split into two halves by a checkerboard of 32 × 32-cell blocks (128 px). The model is fitted on one half and tested on the other, then the halves are swapped.
- **Model A, a scale factor:** σ_emp = k · σ_fit, where k is the robust SD of Δd / √(σ₁² + σ₂²) on the fitting half.
- **Model B, a constant:** σ_emp = s / √2, where s is the robust SD of Δd on the fitting half.
- **Calibrated** if, on the testing half, the robust SD of Δd / √(σ_emp,1² + σ_emp,2²) lies within 0.5 to 2.0 in both directions of the split.
- **Also reported:** the same statistic over all valid cells, multi-peak included, which is expected to fail.
- The factor k (model A) and the constant s (model B), fitted on all of D, are recorded for use on the fresh pair under G-TOPO-DFF-1b. Which model the clause uses is fixed in the clause.

## 3. Ambiguous cells (G-TOPO-DFF-1b, added to TOPO.md in this commit)

On this pair the single-peak cells are 42 % of the cells valid in both stacks, with RMS 0.69 mm. Those numbers were known when the clause was written. The clause is therefore not scored on this pair; its numbers here are reported only as information.
