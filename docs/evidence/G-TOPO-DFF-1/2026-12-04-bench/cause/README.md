# G-TOPO-DFF-1 failure: cause checks, results

This covers the two stacks of the failed run (`tdffa`, `tdffb`). The plan and every criterion were fixed in `PLAN.md` and committed (e4ca1e8) before any of this was computed. Each check is reported as it came out. Analysed with `python/tools/topo_dff_cause.py` (`cause.json`; `dominant_both.npy` is the per-cell single-peak mask). The gate and its limits are unchanged.

## Summary

| Check | Criterion met? | Finding |
|---|---|---|
| 0. Inter-stack geometry | No (cleared) | The reference slices agree to 0.33 px and a scale of 0.99997 |
| 1. Lens landing | **Yes, by the offset criterion** | Stack b lands the lens 0.018 D lower than stack a for the same request (median over slices). The per-slice scatter is not significant by the SD criterion; post-hoc, the two image halves agree slice by slice |
| 2. Flicker and illumination | No (cleared) | Brightness ratio scatters by 0.49 % (line 0.5 %); flicker-phase correlation at most 0.09 |
| 3. Multi-peak fits | **Partly: not the whole cause** | The single-peak cells have no jumps and an RMS of 0.69 mm, but still fail. The multi-peak cells carry 99.8 % of the squared error |
| 3. σ calibration | **No** | Even on single-peak cells, the normalised SD is 3.8 (band 0.5 to 2.0) |

## 0. Inter-stack geometry

ECC of stack b's reference slice (25) against stack a's gives a translation of (−0.32, −0.11) px, scale 0.999969 and correlation 0.99995. The criterion was 1 px or 2.5e-4. The two depth maps compare the same scene points.

## 1. Lens landing

The magnification ratio m of stack b's slice to stack a's is measured for each slice requesting the same diopter. Both stacks' breathing slope is 0.00636 per diopter (0.00637 and 0.00635).

- **Median m = 0.99989.** The criterion was |median − 1| > 3 σ_m / √51 = 1.3e-5. With σ_m = 3.1e-5 from the left and right halves, it is met. In diopters, stack b's lens sits 0.018 D lower than stack a's for the same request. That would make b read nearer, by about 0.018 D.
- **Robust SD of m over slices: 8.2e-5**, against 3 σ_m = 9.4e-5. That is not met: the slice-to-slice scatter of the difference (0.013 D) is not separable from the registration noise.
- **Within each stack**, the measured breathing scatters about a straight line by 0.016 D (a) and 0.018 D (b). That is landing jitter plus registration noise.

So the lens does not land where the HAL reports, by about 0.02 D between two stacks a few minutes apart. That shifts depth by about 0.27 mm at 123 mm, which is half of the 0.49 mm limit.

## 2. Flicker and illumination

Exposure was 20 ms per slice, two whole 100 Hz periods.

- The per-slice brightness ratio b/a has a median of 0.9971 and a robust SD of 0.49 %, just under the 0.5 % line.
- Within each stack, slice brightness, detrended by a quadratic, correlates with the flicker phase (sensor timestamp mod 10 ms) at |r| ≤ 0.07 (stack a) and ≤ 0.09 (stack b), against a line of 0.5. The combined phase correlation is 0.07 and 0.11.
- The largest relative brightness step between neighbouring slices is 3.7 % in stack a and 1.4 % in stack b.

Not implicated, by the criteria fixed beforehand.

## 3. Multi-peak focus curves, and σ calibration

The focus curves were recomputed for every valid cell, with the same functions and registration as the analysis. "Single dominant peak" means: after a 3-slice smoothing, the highest local maximum stands at least twice as far above the curve's minimum as any other local maximum 3 or more slices away. That holds in 55 % (a) and 50 % (b) of the cells valid in both stacks. No valid cell lacked a local maximum.

| Subset | Cells | RMS Δz | Median \|Δz\| | \|Δd\| > 0.5 D | Robust SD of Δd / √(σ₁² + σ₂²) | Robust SD of Δd / σ₁ | Gate |
|---|---|---|---|---|---|---|---|
| D: dominant in both | 4 827 (42 %) | 0.69 mm | 0.47 mm | 0 % | 3.8 | 5.6 | fail |
| R: the rest | 6 678 (58 %) | 11.8 mm | 2.35 mm | 36 % | 11.4 | 16.5 | fail |
| All | 11 505 | 9.04 mm | 0.79 mm | 21 % | 6.0 | 8.7 | fail |

- **The peak jumps are a fit problem.** Every cell that moves by more than 0.5 D has a multi-peak curve in at least one stack, and R holds 99.8 % of the summed squared difference. Restricting to single-peak cells removes the jumps and brings the RMS from 9.04 mm to 0.69 mm.
- **The fit is not the whole cause, by the plan's rule.** D also fails, on both parts.
- **σ is not calibrated, even on clean curves.** On D the normalised SD is 3.8, so the reported σ (median 0.005 D) is about 4× too small. With equal, calibrated σ, Δd / σ₁ would have an SD of √2; it is 5.6.

## Post-hoc (not in the plan; a diagnosis, not a test)

- **The single-peak cells share a common offset, and the landing offset does not explain it.** Stack b reads farther, by a median Δd of −0.028 D (+0.44 mm). Breathing puts b's lens 0.018 D lower than a's for the same request. That would make b read nearer, by about +0.018 D. The signs are opposite: the depth offset is not the measured landing offset, and its cause is unknown. The ECC scale convention was checked on a synthetic 1.002 magnification (it returned 1.00201).
- **Removing that offset** brings D's RMS to 0.51 mm, against the gate's 0.49 mm. The per-cell scatter is still 0.028 D (robust), against a reported σ of 0.005 D, a normalised SD of 3.8.
- **Slice-by-slice landing.** Per slice, the magnification ratio ranges from −0.073 to +0.051 D (RMS 0.023 D about its median). Its left-half and right-half measurements correlate at 0.67 over slices, so most of that variation is common to the whole image rather than registration noise. It also correlates with the slices' lateral shift (r = −0.69 with x), so the lens lands differently along and across the axis. The pre-registered SD criterion (3 σ_m) was not met, because σ_m, estimated from half differences, is itself 3.1e-5. These variations are therefore an observation, not a finding of the check.

## What this says, and what it does not

- **Three things fail at once:**
  - multi-peak fits, which produce every gross jump;
  - the lens not landing where the HAL reports: a 0.018 D offset between stacks, from breathing, and (post-hoc) slice-to-slice landing differences of about 0.02 D RMS with lateral shifts. The common depth offset of the single-peak cells (−0.028 D) has the opposite sign to the breathing offset, so it is not explained;
  - a σ that ignores most of the per-cell scatter.
- **Flicker, illumination and inter-stack geometry are cleared.**
- **Not established:** what the remaining 0.028 D per-cell scatter on single-peak curves is made of. Candidates: per-slice landing jitter (0.016–0.018 D within each stack, which includes registration noise) and noise in the focus measure that σ's model leaves out.
- **No fix is applied here.** Possible next steps:
  - reject or flag multi-peak cells;
  - take each slice's diopter from its measured breathing instead of from the HAL;
  - derive σ from the curve's measured scatter.
- Each of those would need its own gate addendum before a fresh pair of stacks.
