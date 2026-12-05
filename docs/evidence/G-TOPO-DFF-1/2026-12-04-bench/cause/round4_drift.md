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

## Results (computed after the criterion above was committed in 0870c2b)

`topo_dff_cause.py --drift`, output in `round4_drift.json`. The lag between the two captures of a slice is 295–297 s.

| Quantity | First slice → last | Spearman ρ with time | R², ln fit | Residual lag-1 autocorrelation | Verdict under the criterion |
|---|---|---|---|---|---|
| Lateral shift magnitude | 2.72 → 1.08 px | −0.81 | 0.62 | −0.04 | **Settling,** τ ≈ 485 s (8 min) |
| Scale change | 5.1e-4 → 5.9e-4 | −0.21 | 0.03 | 0.84 | **"Random walk"** (\|ρ\| < 0.3) |

- **The lateral drift is settling.** It shrinks smoothly over the hold with an e-folding time of about 8 minutes, and the decay leaves no structure in the residuals. The hold began about 8 minutes after the phone was placed (01:28).
- **The scale change does not trend, but that does not make it a random walk.** It stays at 5–6e-4 at every slice and its residuals are strongly autocorrelated (0.84). The criterion files every case with no trend under "random walk", and it should not have: a constant displacement over a fixed lag is what a steady creep gives (here about 0.07 mm nearer the card every 5 minutes), and so is a fixed lens-landing offset between the stacks. These frames cannot tell those apart, and the label is reported as the criterion gives it.
- **Extrapolation (a hypothesis, not a measurement).** If the lateral decay kept τ = 8 min, the 5-minute lateral drift would fall below 0.1 px about 35 minutes after the hold. The scale term shows no decay, so it would not settle on that evidence. The geometry check on a fresh pair is still what decides.

Commit hashes after two rebases onto main (2026-12-05): the criterion 0870c2b → 9c05b84 → e439df2 (01:50), the results 9d14239 → c857803 → 15b3103 (01:52). Author times are unchanged.
