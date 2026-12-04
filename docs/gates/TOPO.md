# Topography gates (TOPO)

Gates for 3D surface work: height maps from focus, multi-view reconstruction, LED surface cues and roughness. Written on 2026-12-04, before the first evaluated run of any of them. They add to, and never replace, G-HEIGHT and G-DET in [GATES.md](../GATES.md); the rules there hold here: a phone gate passes only on the test phone with its evidence under `docs/evidence/`, twin runs go to `results-twin/` and never count, and no gate is relaxed to make a result pass.

## The physics, stated first

Numbers are for the SM-N950F camera 0 (4.30 mm, f/1.70, 1.40 µm pixels, so a focal length of f_px = 3071 px at full resolution) at the closest focus, 100 mm. They come from the camera's reported characteristics, as in GATES.md.

**Depth from focus.** The defocus blur diameter on the sensor is b ≈ A·v·|D_obj − D_focus|, with aperture A = f/N and image distance v, so blur grows linearly in diopters: 8.1 px per diopter at 100 mm. Depth from focus therefore works in diopters, z = 1/D. The depth of field (circle of confusion 2 px) is 0.49 D = 4.93 mm. A focus curve sampled with at least five slices per depth of field locates its peak to about a tenth of it, 0.49 mm (G-HEIGHT-1). Heights from focus are millimetre-scale, never micrometre-scale.

**Multi-view.** Two views with baseline B see a height change Δz as a disparity change Δd = f_px·B·Δz / z². With sub-pixel matching precision δd, the height precision is σ_z = z²·δd / (f_px·B). Handheld motion of a few centimetres gives tens of micrometres, a hundred times better than focus:

| B | σ_z at z = 100 mm, δd = 0.1 px | 3 σ_z |
|---|---|---|
| 5 mm | 65 µm | 195 µm |
| 10 mm | 33 µm | 98 µm |
| 20 mm | 16 µm | 49 µm |
| 30 mm | 11 µm | 33 µm |

So the multi-view tolerance is set by the baseline and the matching precision, not by the depth of field. Scale comes from the card's printed geometry in view, or from the IMU where no reference is in view.

**LED.** The LED sits beside the lens, so at 100 mm its light arrives a few degrees off the optical axis: near-coaxial. A specular surface reflects it into the lens only where its normal lies near the bisector of the view and light directions; tilting the phone sweeps that bisector, and the IMU measures the tilt. The tilt at which a surface patch's specular peak occurs gives its normal; the width of the peak in tilt gives the specular lobe width (surface slope spread); and lit-minus-unlit at fixed pose separates specular from diffuse (gloss). The angular precision is bounded by the gyro's integrated drift over the sweep and by the lobe width itself.

**Roughness: what a bare phone cannot see.** Ra 0.8–6.3 µm is 80 to 600 times finer than the focus height precision and 3 to 20 times finer than the best multi-view precision above. A bare phone at 31 µm per pixel cannot resolve micrometre heights directly, and nothing here claims to. Roughness is estimated only from lateral and optical cues whose relation to Ra must be calibrated on known specimens:

- **Lay period.** For a turned surface with feed f and tool nose radius r, Ra ≈ f² / (32 r). The feed is a lateral period, which the phone can resolve:

| Ra | f (r = 0.4 mm) | f (r = 0.8 mm) |
|---|---|---|
| 6.3 µm | 0.284 mm, 9.1 px, 3.5 lp/mm | 0.402 mm, 12.9 px, 2.5 lp/mm |
| 3.2 µm | 0.202 mm, 6.5 px, 4.9 lp/mm | 0.286 mm, 9.2 px, 3.5 lp/mm |
| 1.6 µm | 0.143 mm, 4.6 px, 7.0 lp/mm | 0.202 mm, 6.5 px, 4.9 lp/mm |
| 0.8 µm | 0.101 mm, 3.2 px, 9.9 lp/mm | 0.143 mm, 4.6 px, 7.0 lp/mm |

Every period above lies inside the 16 lp/mm sampling limit, but the finest are near it, where the system MTF is low. The tool radius is unknown, so the period alone does not give Ra; it gives an ordering and, once calibrated, a mapping. Periodic feed marks also act as a diffraction grating: the first order leaves at an angle λ/f (3.8 mrad for f = 0.143 mm at 550 nm), visible as coloured bands beside the specular line. That is a second measure of the period that does not depend on resolving it in the image.
- **Specular lobe width** under the LED: rougher surfaces spread the reflection over a wider range of tilts.
- **Texture statistics** of the lit image (contrast, spectral slope).

The GB/T 6060.2-2006 turned specimens are cylindrical convex (ISO 2632/I-1975 Table 4 gives the turned specimen form as cylindrical convex, and the plate's photo shows a horizontal specular line on each). The curvature spreads the highlight across the axis, so lobe widths are measured along the axis direction and compared only between specimens of the same plate.

**Tolerance of the specimens themselves.** ISO 2632/I-1975 (Roughness comparison specimens, Part I: turned, ground, bored, milled, shaped and planed), clause 8 and Table 3: the mean of the readings may differ from the nominal Ra by **+12 % / −17 %**, and the standard deviation may be at most **4 %** of the nominal value for turned specimens. GB/T 6060.2-2006 is a modified adoption of ISO 2632-1:1985; its own table could not be read for this document, so the ISO figure is the cited one, and the GB/T figure is to be confirmed from the standard's text before the roughness gate is evaluated. Source of the ISO text: the public sample of ISO 2632/I-1975 at standards.iteh.ai (catalogue entry iso-2632-1-1975).

## Truth sources

| Truth | Gates | Uncertainty |
|---|---|---|
| The printed micrometer calibration card in view: its printed features, verified against a 300 dpi flatbed scan to 0.02 %. The card is not flat and lies tilted about 16° | G-TOPO-CARD | 0.02 % in length; its shape is not known in advance, which is why the card gates are consistency gates |
| The 0.1 mm double-edged shaving blade lying on the card: a **lower bound and a planarity check, not a step truth** | G-TOPO-MV-1 | Its step over the card is 0.100 mm (nominal thickness, not micrometer-checked) **plus an unknown gap ≥ 0**, and the blade may be tilted or bowed relative to the card, which is not flat either. So it bounds the step from below and tests that a rigid part reads as one plane or a gentle bow; it never gives a step height |
| The card's own edge over whatever lies under it | none (lower bound only) | Card thickness plus an unknown gap; the card's top is its own surface, not the table's |
| The blade's and steel ruler's metal surfaces against the paper and card (gloss), labelled by a mask drawn on the image and committed with the evidence | G-TOPO-LED-1 | — (material is unambiguous by eye) |
| The GB/T 6060.2-2006 turned comparison plate, Ra 6.3 / 3.2 / 1.6 / 0.8 µm, **not yet placed** | G-TOPO-RA | +12 % / −17 % of nominal (the specimen's own tolerance, above) |
| Synthetic surfaces of known height, rendered by `python/holoscope/topo/synth.py` (twin) | G-TOPO-TWIN | exact, but twin only |

Nothing in the scene is flush, flat or aligned: the card has thickness, paper or laminate grain and print relief and may have gaps under it; the blade may stand off the card with a gap and be tilted or bowed; the ruler and the table are on surfaces of their own. No gate and no method may assume a single support plane, contact between parts, or coplanar neighbours. Each part is modelled as its own local surface, and gaps, occlusions and shadows are allowed to exist. Ink and paper differ in albedo and gloss at every printed mark, so photometric methods must cancel albedo (ratio images) and must not read ink relief or gloss changes as height.

The renderer that makes twin truth never shares a model with the estimator: it renders from the surface geometry and a thin-lens camera, and the estimator sees only images and the focus distances a phone would report.

## Software gates (CI and twin)

These test the code, not the physics of the phone. They pass in CI and never stand in for a phone gate.

- **G-TOPO-TWIN-1 depth from focus.** On rendered focus stacks (tilted plane with steps of 2.0 mm and 0.5 mm on a printed texture, with focus breathing, shot and read noise and 8-bit quantisation): the median step height error is within **max(10 % of the step, 0.1 · DOF)**; the RMS height after plane removal on a flat region is at most **0.1 · DOF**; at least **80 %** of textured cells are reported; and the reported uncertainty is calibrated: the normalised error (estimate − truth)/σ over reported cells has a robust standard deviation (1.4826 · MAD) between **0.5 and 2.0**.
- **G-TOPO-TWIN-2 multi-view.** On rendered views of a textured surface with a step, with known poses perturbed by IMU-like noise: the step is within the G-TOPO-MV-1 tolerance T computed from the rendered baseline and δd = 0.1 px. On the twin the rendered step is known exactly (blade thickness plus the rendered gap), so it is scored against that. Cases: an exact 0.1 mm step in contact; the blade standing off by a gap of 0–0.3 mm with a tilt of up to 2° relative to the card; a card with thickness, paper-like micro-texture and printed marks with a few µm of relief and a different gloss. Negative control: the same scene with the blade removed must read a step of 0 within T.
- **G-TOPO-TWIN-3 roughness pipeline.** On rendered turned surfaces with Ra 6.3 / 3.2 / 1.6 / 0.8 µm at the phone's sampling and MTF: the cue orders them correctly and the leave-one-out mapping meets the G-TOPO-RA-2 band. This shows the code can pass the gate; it says nothing about the real plate.
- **G-DET-1** covers every topo kernel: bit-identical output with 1, 2, 4 and 8 threads, and Vulkan within its stated tolerance of the CPU.

## Phone gates

### Depth from focus

G-HEIGHT-1..3 (GATES.md) are the main depth-from-focus gates. G-HEIGHT-1 needs a caliper-measured step of at least 2 mm; none is in view, so it stays unmeasured on the phone until one is. TOPO adds:

- **G-TOPO-DFF-1 repeatability and calibrated uncertainty.** Two focus stacks of the same static scene with the same settings, taken one after the other: over cells reported in both, the RMS of the height difference is at most **0.1 · DOF** (0.49 mm), and the normalised difference Δ / √(σ₁² + σ₂²) has a robust standard deviation between **0.5 and 2.0**. Why: a reported uncertainty is only useful if it predicts the scatter.

### The card's shape

The card is neither flat nor square to the camera, so it is a test of consistency between independent measurements of the same surface, not of a known shape.

- **G-TOPO-CARD-1 tilt.** The plane fitted to the depth-from-focus depth over the card and the plane given by the card's printed geometry (a homography from at least 20 printed points spanning at least 40 mm, with the camera intrinsics in use) agree within **1.5°** in normal direction. Why 1.5°: the plane fit over hundreds of cells makes random error negligible, and an error ε in the depth scale (the focus-distance calibration) tilts the fitted plane by about ε · sin θ · cos θ, i.e. 0.26 ε rad at 16°; 1.5° admits up to a 10 % depth-scale error, which is about what the CALIBRATED focus-distance contract allows without a documented accuracy.
- **G-TOPO-CARD-2 shape.** After removing that common plane, the card's residual shape from depth from focus and from multi-view agree with an RMS difference of at most **0.1 · DOF** (0.49 mm) over cells reported by both. Unmeasured until a multi-view capture of the card exists.

### Multi-view

- **G-TOPO-MV-1 blade: lower bound, planarity, smooth gap.** The tolerance is **T = 3 · δd · z² / (f_px · B)**, with δd = 0.1 px, z the working distance and B the median baseline of the view pairs used, both read from the reconstruction, and f_px from the intrinsics in use. Why δd = 0.1 px: it is the matching precision of a median over the many pixels of each side, where random error has averaged away and sub-pixel bias remains. The blade's step over the card is 0.100 mm plus an unknown gap ≥ 0, so the gate has three parts, all required: **(a) lower bound:** the median height of the blade's top over the card beside it, in each of at least 5 segments along the blade's long edge, is at least **0.100 mm − T**; **(b) planarity:** a quadratic surface (a plane plus a gentle bow) fitted to the blade's top in cells of at least 16 × 16 px leaves a residual RMS of at most **T**, reported with the fitted tilt and bow; **(c) smooth gap:** the implied gap per segment, step − 0.100 mm, follows a straight line along the edge (a rigid, tilted blade) with a residual RMS of at most **T**. The step and the gap are reported, never scored against a value. Power, measured on a synthetic height map (python/tests/test_topo_mv.py on the multi-view branch): (b) and (c) absorb part of a mid-blade kink into the bow and the line, so a kink of 4 · T passes both and one of 8 · T fails; a rigid blade has none, so this limits what the gate says about bending, not its lower bound. The run is evaluable only if T ≤ 0.05 mm (half the blade thickness; at 100 mm that needs B ≥ 20 mm), or the run cannot tell the blade from nothing. Wide|tele stereo from a static phone is a valid source of B; a handheld sweep stays unmeasured on this bench.
- **G-TOPO-MV-2 scale.** Any printed card interval of at least 10 mm, measured in the multi-view reconstruction (3D distance), is within **max(0.5 %, 2 · σ_z / length)** of its printed length.

### LED surface cues

- **G-TOPO-LED-1 gloss.** From lit-minus-unlit frames at a fixed pose, the specular index labels the cells of a hand-drawn mask (metal: blade and steel ruler; diffuse: paper and card) correctly in at least **95 %** of the metal cells and, separately, at least **95 %** of the diffuse cells. Each class is scored on its own because diffuse cells far outnumber metal cells in the frame, so overall accuracy would let a map that calls everything diffuse pass (tightened before the first evaluated run). A cell is scored only if at least 90 % of its pixels carry one label.
- **G-TOPO-LED-2 normals.** From a handheld tilt sweep with the LED on and IMU, the normal of the blade's flat face (from the tilt of its specular peak) agrees with the blade-face normal from the multi-view or depth-from-focus surface within **2.0°**. Why 2°: gyro drift over a 2 s sweep (≈ 0.1°) plus the half-width of a polished steel lobe and the plane-fit error of the reference. Unmeasured until a handheld capture exists.

### Light: ratio images, depth edges, shadows and photometric stereo (rear sources only)

Sources: the rear flash (its two driver nodes may be one emitter or two), the heart-rate module's red and IR LEDs beside it if the camera can see their light (the IR LED is likely blocked by the IR-cut filter), and the room. Their positions relative to the lens come from hs-capture's calibration; a source whose position is not calibrated is not used for geometry. The phone is static on this bench: light diversity comes only from sources at different positions, never from moving the phone. Gates that need a handheld tilt or highlight sweep stay unmeasured on the phone and are labelled so, with twin evidence only.

Physics, stated first:

- **Ratio images cancel albedo, not gloss.** With the unlit frame I₀ subtracted, a Lambertian point under source k gives Iₖ − I₀ = ρ · Φₖ · max(0, n · lₖ) / rₖ², so the ratio of two sources (I₁ − I₀) / (I₂ − I₀) is free of the albedo ρ and leaves shading and shadow only. Ink is glossier than paper: its specular part does not cancel, so a printed mark can still show in a ratio image; a method must not read that as slope or height.
- **A shadow is stereo between the light and the lens.** A step of height Δz at working distance z, lit by a source offset b⊥ from the lens across the edge, casts a visible shadow w = f_px · b⊥ · Δz / z² pixels wide, on the side away from the source. At z = 100 mm, f_px ≈ 3071 and b⊥ ≈ 10 mm that is about 0.31 px for the 0.1 mm blade (≈ 10 µm on the card), and about 3.1 px per mm of step. Such a shadow cannot be resolved as a width, but it can be measured as an area: in the ratio image against a source that lights the shadow, the shadow is a dip whose integral across the edge is w in pixels whatever the blur. An edge parallel to b⊥ casts no shadow from that source.
- **Shadow height precision.** Δz = w · z² / (f_px · b⊥). With δw = 0.05 px (the dip area's bias limit after a median along a segment of at least 100 px of edge) and b⊥ = 10 mm, the precision is 3 · δw · z² / (f_px · b⊥) ≈ 0.049 mm at 100 mm. A 10 % uncertainty in b⊥ scales Δz by 10 %.
- **Photometric stereo from a static phone is ill-conditioned.** The rear sources are within about 6° of the lens axis, so intensity changes only with the normal's component along the source baselines; with sources on one line, only one slope component is observable, and the error grows as 1 / sin(spread). The light is about 100 mm away, so the falloff 1 / r² and the direction lₖ vary across the field; the near-light model needs the surface's distance (from depth from focus or multi-view), which it then refines. A handheld tilt sweep, tracked by the IMU, would spread the light directions by tens of degrees; it is unmeasured here.
- **Highlights** need the normal to bisect the directions to the light and the camera. With the phone static and the parts tilted about 16°, no flat face shows a highlight; the highlight sweep is twin-only on this bench (G-TOPO-LED-2 covers its phone gate).

Twin gate:

- **G-TOPO-TWIN-4 light methods.** On the rendered bench (a card with thickness, bow, paper texture and printed marks with a few µm of relief and a different gloss; a rigid blade standing off it by a gap of 0–0.3 mm with a tilt; sources at the positions hs-capture reports, or at 8 mm and 14 mm from the lens if none are reported yet): (1) ratio images suppress print contrast by at least 10 × (G-TOPO-RATIO-1's measure); (2) depth edges reach recall and precision of at least 0.9 with the sign right on at least 95 % of matched edge length, on edges whose predicted shadow is at least 0.1 px; (3) shadow heights per segment are within 3 · δw · z² / (f_px · b⊥) of the rendered step (blade plus gap); (4) near-light photometric stereo recovers the observable slope component of the card to within 1° (median over cells), and printed marks do not appear as slope (median difference from the paper around them at most 0.5°); (5) the highlight sweep, with a rendered handheld tilt, gives the blade-face normal within 1°. Negative controls: swapping the two sources' positions flips every edge sign and fails (2); a scene without the blade gives no blade edge and a shadow height of 0 within the precision; treating ink as height (no ratio) fails (4)'s print check.
  - **Method B, sign from depth (added 2026-12-04, before its first run; method A, the shadow-side rule, failed (2) on held-out seeds 10–13 and stays reported as it is).** Each start's sign comes from a depth map instead of the shadow's side: the median height of the depth cells in a band on the source side of the start (4–36 px along the source direction, ±32 px across it) against the band on the far side; the side that is higher by at least 3 standard errors (robust spread of each band, at least 3 cells per band) is the higher side, and a start whose difference is not significant keeps method A's sign. Depth inputs, each scored separately against (2), with parameters taken from measurements and fixed here: **DFF** (the phone pipeline: cells every 4 px, each the mean height over a 13 × 13 px window; noise σ_d = 0.051 D per stack, from G-TOPO-DFF-1's median stack-to-stack difference of 0.049 D; a different focus peak in 11 % of cells per stack, offset uniform within ±2 D, which gives G-TOPO-DFF-1's 21 % of cells that disagree by more than 0.5 D; 6 % of cells reported, as on the phone) and **MV** (cells of 16 × 16 px, each the median height of its cell; noise 0.0068 mm, the largest planarity RMS of G-TOPO-TWIN-2; 98.5 % of cells reported, as in TWIN-2). Tuning on seeds 0 and 1 only; then frozen in a commit; then held-out seeds 20–23, rendered after that commit, scored once. Negative controls: the blade removed gives no blade edge; for the swapped-source control the two sources are rendered on opposite sides of the lens (8, 0, 0) mm and (−14, −3, 0) mm and the detector is given each other's positions. Method A's sign must then flip on at least 90 % of the starts it finds; method B's depth sign cannot flip by construction, so the control must fail (2) through detection (recall or precision below 0.9), and the flipped shadow-side sign is reported beside it.
  - **Method B swapped-source control, criterion for the next fresh control seed (added 2026-12-04 after control seed 30).** The detection clause above cannot discriminate: on seed 30 precision is 0.832 whether the detector is told the true or the swapped positions. For method B the control is therefore scored on the shadow heights: on the same render, for every source, the median shadow-height bias with swapped positions must differ from the bias with the true positions by more than 3 · T_s (that source's T_s at the true positions). Method A's criterion (sign flips on at least 90 % of starts) is unchanged. Seed 30 is not scored against this criterion; it is reported as an observation (flash 0.122 mm against 0.225 mm, HR LED 0.240 mm against 0.162 mm).

Phone gates (each written before its first evaluated run; truth drawn on an unlit frame and committed before any lit frame is analysed):

- **G-TOPO-RATIO-1 albedo cancellation.** From two rear sources at calibrated, distinct positions and an unlit frame: over the hand-drawn ink and paper regions of the card, the median |ln R| difference between ink and the paper beside it is at most **0.1 ×** the median |ln I| difference in either lit frame (albedo suppressed at least 10 ×). Evaluable only if the camera sees both sources' light.
- **G-TOPO-EDGE-1 depth edges.** The multi-flash depth-edge map, against edge polylines drawn by hand on an unlit frame (the blade's outline and the card's outline), matched within 2 px: recall and precision each at least **0.8**, over edges whose predicted shadow from the lower-bound height (blade 0.1 mm; card edge its thickness, measured from the DFF map as a lower bound) is at least 0.1 px for some source; and the sign (which side is higher) right on at least **90 %** of matched edge length. Why lower than the twin: the real edges are not straight, the card's edge is soft, and the source positions carry calibration error.
- **G-TOPO-SHADOW-1 shadow step, a lower bound.** Per segment along the blade's long edge (at least 5 segments, each at least 100 px of edge), the shadow height from each usable source is at least **0.100 mm − T_s**, with T_s = 3 · δw · z² / (f_px · b⊥) + 0.1 · Δz (δw = 0.05 px; the second term is the b⊥ calibration), and two sources with different b⊥ agree within **T_s** per segment. The gap (shadow height − 0.100 mm) is reported, never scored. Evaluable only if T_s ≤ 0.05 mm.
- **G-TOPO-PS-1 near-light photometric stereo.** The card's slope component along the source baseline, from near-light photometric stereo seeded with the depth-from-focus distance, agrees with the G-TOPO-CARD-1 reference plane's within **3°** (median over cells of the card), and on the printed marks the median slope differs from the paper around them by at most **1°** (ink not read as slope). Full normals need the handheld sweep: unmeasured.
- **G-TOPO-FUSE-1 fused height.** The fused height map (depth from focus and multi-view for the low frequencies, photometric slope and shadow heights for edges and the high frequencies) meets G-TOPO-MV-1's three parts on the blade (lower bound, planarity, smooth gap) with T the fused map's stated uncertainty, which must itself be at most 0.05 mm; and the printed marks read as no height (median within T of the paper around them).

### Roughness (pending specimen)

**Pending specimen**: these gates are evaluated only once the GB/T 6060.2-2006 turned plate is in view. Until then they are reported as unmeasured, and the twin gate G-TOPO-TWIN-3 is all that runs.

- **G-TOPO-RA-1 ordering.** The roughness cue, from at least three captures per specimen, orders the four specimens correctly (Spearman ρ = 1), and adjacent grades are separated by more than the combined standard error of their cue values.
- **G-TOPO-RA-2 Ra.** A monotone mapping from cue to Ra, a power law log Ra = a + b · log c with b constrained to the sign the physics gives, is calibrated leave-one-out: fitted on three specimens and used to predict the fourth, for each specimen in turn. Every held-out estimate lies within **−17 % / +12 %** of its nominal Ra (the specimen tolerance above). The two end specimens are predicted by extrapolation; they are inside the gate, not excused from it.
- **What a pass means.** The specimens' own Ra is known only to within that same tolerance, which is more than a third of the gate's tolerance, so a pass shows the phone grades the plate as consistently as the plate's specification allows; it is not a calibrated Ra measurement, and the result says so. Ordering (G-TOPO-RA-1) is the robust part.

## Evidence

Each run writes `docs/evidence/<gate>/<date>-<config>/` with the raw data or crops, the command, and `result.json` as in GATES.md, plus the quantities the tolerance was computed from (z, B, f_px, δd, DOF) so the threshold can be recomputed. A gate is **unmeasured** until such a directory exists for it.
