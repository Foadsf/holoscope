# Round 4 hold A1: is the drift settling or a random walk? (off the phone; no DFF verdict)

Written before anything below is computed. The data are the baseline stacks of hold A1 (`tdffe1`, `tdfff1`), already captured. G-TOPO-DFF-1 and G-TOPO-DFF-1b are not scored on them; the pair stays NOT MEASURED.

**Measure.** For each slice i (0–50), register `tdfff1` slice i to `tdffe1` slice i (ECC similarity, as `topo_dff_cause.ecc`). This gives d_i = (tx, ty, scale − 1). Both frames request the same focus, so breathing cancels. d_i is the bench's displacement over the lag between the two captures of slice i, about 5.5 minutes and nearly constant. Its time is t_i, the sensor time of `tdffe1` slice i, measured from the first slice.

**Models.**

- **Settling:** a decaying displacement x(t) = A · exp(−t / τ) + c gives d_i = A′ · exp(−t_i / τ) with the same τ. So |d_i| shrinks with t_i, smoothly.
- **Random walk:** independent increments give d_i with no trend in t_i. Neighbouring d_i share most of their window, so they are correlated either way; that alone separates nothing.

**Criteria, for the shift magnitude |(tx, ty)| and for the scale separately.**

- **Settling** if all three hold:
  - Spearman ρ between |d_i| and t_i is ≤ −0.7;
  - a fit of ln|d_i| linear in t_i explains R² ≥ 0.6;
  - its residuals have a lag-1 autocorrelation ≤ 0.5, so the trend accounts for the structure.
  - τ is reported.
- **Random walk** if |ρ| < 0.3.
- **Otherwise mixed or inconclusive,** reported as it comes.

A null or mixed result is reported as such. Nothing here changes a gate or a capture rule; the bench still has to be stable before the DFF set is taken.
