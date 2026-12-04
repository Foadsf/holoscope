# G-TOPO-DFF-1 failure: separating the cause, plan fixed before any number is computed

These are the checks on the two stacks of the failed run (`tdffa`, `tdffb`; same build, one lock session). Each check, its measure, and the result that would implicate or clear its cause are fixed here and committed before the analysis runs. Every check is reported, including null results. The gate is unchanged: RMS of the height difference at most 0.49 mm, as written; normalised robust SD 0.5 to 2.0. No fix is made in this step.

## 0. Inter-stack geometry (added: a cause the three below would otherwise mix in)

Each stack is registered to its own reference slice (25). If the scene or the phone moved between the stacks, the same cell is a different scene point in the two maps.

- **Measure:** ECC similarity (OpenCV, affine, on the 4× reduced luma, as `topo_phone.register_chain`) of stack b's slice 25 against stack a's slice 25. Report its translation and scale.
- **Implicates misregistration:** a translation of at least 1 px (a quarter cell), or a scale differing from 1 by at least 2.5e-4 (0.5 px at 2000 px radius).

## 1. Lens landing (focus breathing as a lens-position meter)

- **Measure:** for each slice i, ECC similarity of b_i against a_i (the same requested diopter), giving a magnification ratio m_i = scale(b_i → a_i). Breathing makes the magnification a function of the lens position, so m_i ≠ 1 means the two stacks put the lens in different places for the same request.
- **Conversion to diopters:** each stack's own breathing slope, d(scale)/d(D), from a straight-line fit of `scale_measured` against the reported diopter in `results.json`, averaged over the two stacks. Then Δd_i = (m_i − 1) / slope.
- **Noise floor:** the same ECC run separately on the left and right halves of the image. σ_m is the robust SD over slices of (m_left − m_right) / 2, the error of the full-image m being no larger than that.
- **Implicates the lens:** the robust SD of m_i over slices exceeds 3 σ_m, or |median(m_i) − 1| exceeds 3 σ_m / √n.
- **Also reported:** each stack's residual of `scale_measured` about its straight-line fit, converted to diopters (within-stack landing jitter plus registration noise).

## 2. Flicker and illumination

- **Measure:** the mean luma of each slice, and the ratio r_i = mean(b_i) / mean(a_i). Exposure is 20 ms for every slice, two whole 100 Hz periods, so a steady 50 Hz supply leaves no flicker by design.
- **Frame times:** each slice's sensor timestamp from its report, `image.t_sensor_ns`, taken modulo 10 ms as the flicker phase.
- **Implicates illumination:** the robust SD of r_i exceeds 0.5 %; or, within either stack, the slice means, detrended by a quadratic in slice index, correlate with the flicker phase (sin and cos), with |r| at least 0.5 over 51 slices.
- **Effect on depth:** the focus measure scales with brightness, so a relative brightness change between neighbouring slices moves the centroid peak. Reported as the largest relative step between neighbouring slices.

## 3. Multi-peak focus curves, and whether σ is calibrated

- **Measure:** each cell's focus curve, the 13 × 13 px box sum of the modified Laplacian on every warped slice at the cell centres, recomputed with the same functions as `dff.run_reference`, from the same registration as the analysis in `results.json`.
- **Dominant single peak, decided per cell and per stack before any comparison:**
  - smooth the curve with a 3-slice running mean;
  - base = its minimum; p1 = its highest local maximum (strictly above both neighbours; the end slices are not maxima); p2 = its highest local maximum at least 3 slices away from p1.
  - The curve is dominant if it has no p2, or if p1 − base ≥ 2 (p2 − base).
- **Subsets** of the cells valid in both stacks (flags == 1): D, dominant in both stacks; R, the rest.
- **For D, R and both together:**
  - RMS of Δz;
  - median |Δz|;
  - fraction with |Δd| > 0.5 D;
  - robust SD of Δd / √(σ₁² + σ₂²) (gate band 0.5 to 2.0);
  - robust SD of Δd / σ₁ (√2 if σ is calibrated and equal in both stacks).
- **The fit is the cause** if D meets both gate parts (RMS ≤ 0.49 mm, normalised robust SD in 0.5 to 2.0) and R fails. If D also fails, multi-peak fits are not the whole cause, and the share of the failure that D and R each carry is reported.
- **σ calibration:** the reported σ is calibrated within D if the robust SD of Δd / √(σ₁² + σ₂²) over D is within 0.5 to 2.0.
