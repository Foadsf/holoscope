# Acceptance gates

A feature is done only when its gate passes on a real phone, with the evidence committed under `docs/evidence/`. A build, a demo, an emulator run or a twin run does not count (the only exception is G-CRASH-1, which is an emulator gate by definition, and G-TWIN and G-DET, which are software gates). These gates were written on 2026-12-04, before the first evaluated run. They are never relaxed to make a result pass: fix the cause, or report the failure.

**Phase 1 is a proof of concept on one phone.** Every gate here is evaluated on the SM-N950F (LineageOS 20, Android 13, Exynos 8895, Mali-G71) with its own quirks built in: the camshim telephoto bridge, the black level of 0, `adb root`, the big cores, Mali-tuned Vulkan. Phase-1 gates are therefore N950F gates; a pass says nothing yet about other phones. Phase 2 makes the app independent of hardware, vendor, OS and architecture. To keep that a refactor and not a rewrite, the device-specific parts sit behind a thin per-device profile with its calibration data in a file, and the core algorithms stay portable.

Area gates written by the parallel workers live beside this file and follow the same rules: [gates/CAPTURE.md](gates/CAPTURE.md) (RAW, HDR, LED, tremor, multi-camera), [gates/TOPO.md](gates/TOPO.md) (depth from focus, multi-view, surface, roughness), [gates/NN.md](gates/NN.md) (learned models), [gates/UX.md](gates/UX.md) (interface). Where a gate ID appears both here and there, the area file's text is the one evaluated, and its truth comes from the table below.

## The physics, stated first

The microscope is the phone alone. Its main camera focuses no closer than its `LENS_INFO_MINIMUM_FOCUS_DISTANCE`, so its magnification is small and the gates are set by two limits that follow from the camera's own reported characteristics:

- **Sampling.** The object-space pixel is `p / m` with `m = f / (u − f)`, so the finest period one frame can record without aliasing is two object pixels (Nyquist).
- **Optics.** The object-side numerical aperture is `NA = sin(atan(f / (2N) / u))`; the incoherent cutoff is `2 NA / λ` (λ = 550 nm). Nothing, super-resolution included, recovers detail beyond it.

The script [`python/holoscope/optics.py`](../python/holoscope/optics.py) computes every limit below from the reported focal length, f-number, pixel pitch and closest focus. For the test phone (SM-N950F camera 0: 4.30 mm, f/1.70, 1.40 µm pixels, 4032 × 3024, closest focus 10.0 D = 100 mm):

| Quantity | Value at 100 mm |
|---|---|
| Magnification m | 0.0449 |
| Object pixel | 31.2 µm |
| Pixel Nyquist L_s | 16.0 lp/mm (62 µm period) |
| Object-side NA | 0.0126 |
| Diffraction cutoff L_o | 46.0 lp/mm (21.7 µm period); Rayleigh 26.5 µm |
| Single-frame limit L = min(L_s, L_o) | 16.0 lp/mm, limited by sampling |
| Field of view | 126 × 94 mm |
| Depth of field (circle of confusion 2 px) | 4.93 mm (0.49 D) |

So a bare phone is a measuring magnifier: tens of micrometres, not micrometres. The single frame is limited by sampling, which is the one limit computation can move: multi-frame super-resolution can push towards the optical cutoff, at most about 2.9 × finer. Every micrometre claim beyond that needs added optics. A clip-on lens is a recommendation in the user guide, never a dependency, and none of these gates assumes one.

## Truth sources

Nothing on the bench is flush, flat or aligned: no two parts (card, blade, anything under them) are assumed to share a plane, and every height or length is taken on the surface it belongs to.

Each gate names its truth. A gate is evaluated only with a truth whose uncertainty (k = 2) is at most a third of the gate's tolerance, and the truth's uncertainty is recorded with the result. Truth comes only from what is in the phone's view on the bench; nothing is bought, printed or placed for a gate, and no experiment is asked of the user. A gate whose truth is not in view is reported as **unmeasured**, never evaluated against a substitute.

### The calibration card: the single length truth

The project owner's "Microscope Micrometer Calibration Ruler", a printed transparent film card, is the canonical calibration and test target. The owner's 300 dpi flatbed scan of it (`calibration.pdf`, one 1227 × 819 px page, 85 µm per scan pixel) is the reference; the scan is not committed. The repository holds the card's specification (features and nominal dimensions) and a detector for it, as holoscan-core does for its ChArUco board.

| Card feature | Nominal | Truth for | Verified by the scan |
|---|---|---|---|
| (a) Cross reticle, "coordinate shaped", ±10 mm on both arms, DIV 0.1 mm | 20 mm per arm | scale in x and y, orthogonality of the arms, distortion | yes: tick positions |
| (b) Square grid, about 25 mm across, pitch to be measured (the scan moirés; probably near 0.1 mm), with tick rulers along two edges | about 25 × 25 mm | x and y pitch together, perpendicularity, a dense distortion and flat-field map, stitching truth; its outer edge is a slanted-edge MTF target | yes: outer size and edge rulers; the fine pitch only through the phone |
| (c) Line ladder: 0.01, 0.02, 0.03, 0.05, 0.07, 0.10, 0.20, 0.30, 0.50 mm | widths | **presence or absence only**, and "no invented detail" checks (no line appears where the optics cannot resolve one) | no: the widths are below or near one scan pixel; the printer may not have reproduced the finest. Never width truth |
| (d) 0–50 mm ruler (ticks 0.25 mm, longest every 10 mm) and 0–2 in ruler (ticks 0.05 in, "1 inch = 25.4 mm") | 50 mm, 2.000 in | long-baseline scale; the inch ruler is an internal cross-check of the mm ruler and of (a) | yes: 2.000 in spans 598.91 scan px against 600.00 for an exact 300 dpi (41 ticks, 0.47 px RMS): print and scanner differ by 0.18 % in absolute scale, and the scan does not say which of the two carries it. The scan's 85 µm pixels are too coarse to give the mm-to-inch ratio within that |
| (e) Round particle circles, increasing diameter, labelled in µm (labels read through the phone) | labelled diameters | blob size and measurement-tool truth | only for circles of at least 0.3 mm (≥ 3.5 scan px); smaller circles are presence checks |

Rules for the card:

- **Its own accuracy is established first.** The card is cheap print, not certified. Before anything is scored against it, (a), (b) and the mm ruler are measured against each other and against the inch ruler in phone captures, and the resulting card uncertainty is recorded here; until then the only figure is the scan's 0.18 % difference in absolute scale between print and scanner, which does not bound the features' scales relative to each other. A scale error smaller than the card's uncertainty is reported as "within card truth", not as a pass or fail by a margin the card cannot support.
- **Absolute scale is the scanner's.** The card's only scale reference is the owner's flatbed scan, and the scan cannot tell the print's scale error from the scanner's own. The card's absolute scale therefore carries that one observed 0.18 % as a standard uncertainty, 0.36 % at k = 2, and it enters every interval's truth budget (`card_abs_uncertainty`). That is above a third of G-SCALE-1's 0.5 %, so on the card alone every G-SCALE-1 interval is unmeasured; the rule stays. No further scan is asked for.
- **Relative results are reported apart.** Ratios between the card's own features do not depend on its absolute scale: the inch ruler against the mm ruler (25.4 mm per inch exactly) tests the print's internal consistency, and the grid's pitch against both. Scale judgements report them beside the verdict, together with angles and repeatability, and never fold them into it.
- **Edge positions carry their own uncertainty.** Line edges are rough at this scale (film and ink grain, ink spread, print relief and gloss). Each feature's edge-position uncertainty is measured from the scatter of edge residuals along it, and positions come from lines fitted over long spans, never from single ticks.
- **The card is not flat, and nothing is flattened.** No glass is placed on it: real specimens are not flat either. G-SCALE, G-MEAS and G-STITCH are evaluated on the card as it lies. The card's surface shape and the lens distortion are estimated jointly (depth from focus over a focus sweep, the known pitches of (a), (b) and (d), tilt and homography fits), and a length counts only when measured on the surface its endpoints belong to, with the local shape, never one global plane.
- **Plane orientation comes from the image.** The card's pose comes from its own features (homography or pose from (a) and (b)); gravity from the accelerometer is a prior and a cross-check, and their disagreement is reported. The accelerometer reads 10.20 m/s² at rest on this phone, so its bias must not set the plane.
- **Truth and fit are kept apart.** A calibration fitted on one set of card features is validated on features not used in the fit (for example: fit on the mm ruler, validate on the reticle, the grid and the inch ruler), or on a spatial hold-out (fit one half of the field, validate the other). Both are reported, and each result says which one its verdict uses.
- **Nothing off the card shares its plane.** The card has a thickness and may have gaps under it: its own edge is a step of thickness plus gap, so a lower bound only. The steel ruler beside it and the table are not on the card's surface and are not truth.
- **Coverage.** The reticle's vertical arm gives 20 mm of y truth and the grid about 25 mm; G-SCALE-1 in y is reported over the span they cover, and any longer y span as unmeasured.

Baseline only, from another app (android-microscope, branch `note8/bench-calibration`, same phone and card, card tilted 16°, single view): 50 mm on the held-out mm ruler read 49.979–49.988 mm, the residual along the ruler was a smooth wave of about ±10 µm with a ~25 mm period, and a draft scale criterion failed at 1.42× its tolerance. These numbers motivate the joint shape-and-distortion fit; they are not results of this app.

### Other truths

| Truth | Gates | Uncertainty |
|---|---|---|
| The 0.1 mm shaving blade in view: its edge, slanted to the pixel grid | G-RES (slanted-edge MTF) | the edge is sharper than the camera by ≫ 10 ×; a gap under it raises the edge by far less than the 4.9 mm depth of field, but the edge's own height is recorded in the evidence |
| The same blade's thickness | G-HEIGHT, lower bound and planarity only | its step over the card is 0.1 mm plus an unknown gap, and the blade may be tilted or bowed: **not** a step-height truth. G-HEIGHT-1 stays unmeasured until a step of known height is in view |
| Turned roughness comparison specimen to GB/T 6060.2-2006, patches Ra 6.3, 3.2, 1.6, 0.8 µm (a photo of it is the reference; not committed) | roughness gates in [gates/TOPO.md](gates/TOPO.md): correct ordering of the four patches, and Ra within the standard's tolerance | **pending specimen**: not in view and not captured until it is placed. The tolerance on nominal Ra is to be read from the standard (or JJF 1099-2018, which references it); the commonly quoted +12 % / −17 % is unverified |
| Camera sensor timestamps (`SENSOR_TIMESTAMP`, REALTIME source) and display present times (`EGL_ANDROID_get_frame_timestamps` where available, else the buffer swap), on one clock | G-LIVE, G-TIME, G-RAW-1 | on the phone |
| `/sys/class/thermal`, `dumpsys battery`, logcat | G-SOAK, G-CRASH | on the phone |
| LibRaw (`rawpy`), `tifffile`, `trimesh` on the PC | G-RAW, G-EXPORT | — |
| Mains-lit room (50 Hz mains, 100 Hz flicker) | G-LED-3 | — |
| The sim3d twin, for anything that needs motion or variation on the bench | none: twin results go in their own column and never count as phone results | — |

## Gates

"Phone" means the test phone running the debug build of the commit under test, camera 0, unless a gate says otherwise. Thresholds marked † are computed from the camera's reported characteristics by `optics.py`; the SM-N950F value is shown.

### G-RES: lateral resolution

The limiting resolution R of an image is `min(f10, Nyquist of the image's own grid)`, where f10 is the frequency at which its edge MTF (ISO 12233 slanted-edge e-SFR, computed by `python/holoscope/gates/sfr.py`) falls to 0.10, converted to object lp/mm with the scale of G-SCALE-1. The Nyquist cap stops a single frame from claiming detail its pixel grid aliases.

Edges: the blade edge and the outer edge of the card grid (b). The line ladder (c) gives presence checks only, never a width.

- **G-RES-1 single frame.** The app's photo at the closest focus, field centre, both edge orientations: R ≥ **0.70 L†** = **11.2 lp/mm** (89 µm period).
- **G-RES-2 super-resolution.** The super-resolved image (2 × grid) from one handheld or stand-held burst: R_sr ≥ **1.25 × R_1**, where R_1 is the same measure on one frame of the same burst processed by the same pipeline without the multi-frame merge, **and** R_sr > L_s† (16.0 lp/mm), i.e. beyond what any single frame can record. Upper bound for reference: L_o† = 46.0 lp/mm.
- Method check: on synthetic edges of known Gaussian blur, `sfr.py` recovers f10 within 2 % (unit test).

### G-SCALE: scale

- **G-SCALE-1 calibrated in view.** After one calibration on a truth length at a focus setting, every other truth interval of at least 300 px measured at that setting, anywhere in the central 80 % of the field and in both axes, is within **max(0.5 %, 1 object pixel)** of its truth length. Includes whatever distortion correction the app applies.
- **G-SCALE-2 from focus, no reference in view.** After the one-time per-phone calibration of scale against focus distance (truth at three or more focus settings), and with the app's focus-peak search, the scale at a focus setting not used in the calibration is within **max(1.0 %, 0.2 · DOF / u)†** = **1.0 %**. Why: an object that looks sharp may lie anywhere within the depth of field, which changes the magnification by DOF/u (4.9 %); a sampled focus-curve peak locates it to a fifth of that. Scope when the calibration and test truth come from one card (`card_abs_cancels`, judge `python/holoscope/gates/scale2.py`): a single error in that card's absolute scale multiplies both truths alike and cancels from the prediction error, so only that global term leaves the budget; the card's local print errors, the tick scatter and the fit uncertainties stay in every test's budget, and the judge refuses the flag when the points come from more than one artefact. G-SCALE-2 then proves that the scale is predicted from focus **relative to the card's own scale**; its absolute accuracy stays bounded by the card's absolute scale uncertainty (0.36 % at k = 2 for the current card), and every G-SCALE-2 number is reported with that bound beside it.
- The uncalibrated scale (thin lens from the reported focal length and focus distance) is measured and reported, not gated; the app marks it "≈".
- G-SCALE-2's data are captured under [gates/SCALE2_PLAN.md](gates/SCALE2_PLAN.md): one geometry per data set, distinct focus settings from depth across the tilted card, and the held-out band chosen by rule before the data.
- **G-SCALE-0 no scale without a valid focus.** The app shows or records a scale only when all three hold:
  - (a) the lens reports a finite focus distance above 0 D;
  - (b) the focus has settled: manual focus (AF off), or autofocus in FOCUSED_LOCKED or PASSIVE_FOCUSED;
  - (c) the focus setting lies where the scale model has support. On a camera with calibrated heights, that is within FOCUS_MATCH_D (0.02 D) of one of them, for a calibrated scale, or within M = 1.0 D of the calibrated settings' range, for the "≈" thin-lens scale. On a camera with no calibration, it is the lens's own focus range (0 D to LENS_INFO_MINIMUM_FOCUS_DISTANCE), provided the lens's focus distances are not UNCALIBRATED.

The decision gives one of three tiers, and nothing measured gets an unmeasured number:
  - **CALIBRATED**: (a) and (b) hold, the focus is within FOCUS_MATCH_D of a calibrated setting, and at a manual focus (d) holds. Everything may use the scale: the readout, the bar, a Measure length, and a photo's `um_per_px` and plane distance.
  - **APPROX**: (a), (b) and (c) hold, but there is no calibration at this focus. Only the live readout and bar show the thin-lens scale, marked "≈", as a guide. The Measure engine refuses with the reason. A photo records `scale_source` "approx_thin_lens", with `um_per_px` and the plane distance null and the reason. The thin-lens scale's error at up to M = 1.0 D from a calibrated setting is unmeasured until G-SCALE-2 gives the scale-against-focus curve, so M is a guide's limit, not an accuracy claim.
  - **UNKNOWN**: anything else. "Scale unknown": no number, no bar and no length; a photo records `scale_source` "none", `um_per_px` null and the reason.

- **(d) Sharp at the calibrated setting** (added 2026-12-05, before any data of its own). A manual focus says where the lens is, not where the specimen is. A specimen that is not sharp at a calibrated setting D_cal lies at another distance, and its scale is off by about as much as its distance. The calibrated plane distance H holds only for a specimen at that plane. So at a manual focus, CALIBRATED also needs a passing **focus check**:
  - **The check:** a bracket of 11 focus steps from D_cal − 0.30 D to D_cal + 0.30 D (0.06 D apart), with the app's centre focus score on each (the same score and two-frame mean as the focus search). D_peak is the vertex of a least-squares parabola fitted to all 11 scores. The lens is then put back at the setting it was at.
  - **It passes** when all of these hold:
    - the parabola opens downwards and its vertex lies inside the bracket;
    - the curve is not just noise: the parabola's fall over half the bracket, |a| · 0.30², is at least 3 times the fit's residual RMS;
    - |D_peak − D_cal| ≤ **SHARP_TOL · D_cal**, with **SHARP_TOL = 0.005**. At 8.62 D that is ±0.043 D.
  - **The estimator was changed on the twin, before any phone data** (amended 2026-12-05; the threshold did not change). The first wording used `FocusSearch.peak`, a parabola through the best score and its two neighbours, with a 1.05 max/min flatness test. On the twin's flat, noisy curve near the peak, that vertex scattered by about ±0.04 D between neighbouring settings, so the check would have passed or failed at random near ±0.045 D. The least-squares fit over all 11 points scattered by 0.0035 D (SD, nine settings). The 1.05 ratio would also have called the phone's curve flat: 13.3 to 13.6 over ±0.3 D in `report_gs4p.json`.
  - **Settled samples and the lens's own range** (amended 2026-12-05, after the phone check FAILED on the second bench; that bench is now seen for (d), so this change is validated only on the next one). In all 13 sweeps of that run, the first sample scored the same as the lens's starting setting, within 3 %, while the next sample jumped 7–9 %. So the frames being scored predated the move (`docs/evidence/G-SCALE-0/2026-12-05-focus-check/DIAGNOSIS.md`). From now on, every sweep (this check and the focus search) works like this:
    - **A sample counts** only from a frame whose own capture result, matched by sensor timestamp, meets all three conditions:
      - it arrived at least two results after the step was requested;
      - it reports LENS_STATE STATIONARY (when the lens reports a state);
      - its LENS_FOCUS_DISTANCE is within **SAMPLE_TOL = 0.03 D** (half the check's step) of the step plus the sweep's start offset. That offset is the reported minus the requested focus at the manual setting the sweep starts from, and 0 when it starts from autofocus. A lens that reports a steady offset from the requested focus still settles.
    - **Its position** is that reported focus, not the requested one.
    - **A step with no such frame within 1.0 s is dropped.** The check needs at least 9 of its 11 steps, or it fails with "no focus peak".
    - **The focus search used as a reference** (the photo's `focus_search`, the `focus_search` intent without `lo`/`hi`) spans the lens's own range, 0 D to LENS_INFO_MINIMUM_FOCUS_DISTANCE, in 21 steps. A fine pass of 11 steps, ±0.5 D around the best coarse step, follows, and the peak is the fine pass's. An end of a sweep is not a peak: a best sample at a sweep's first or last step gives no peak (`peak_diopters` null). When that end is an end of the lens's range, the report says so (`at_range_end`, with a warning).
    - SHARP_TOL, the bracket and the fit are unchanged.
  - **Without a passing check**, CALIBRATED becomes APPROX with the reason:
    - none at this setting: "focus not checked at 8.62 D";
    - a failed check: "not sharp at 8.62 D: best focus 8.41 D (−0.210 D, at most ±0.043 D)", or "no focus peak within ±0.30 D of 8.62 D".
  - **Which check counts:**
    - A photo at a manual focus on a calibrated setting runs its own check just before the shot.
    - The live readout, the bar and Measure use the latest check. It holds while the focus setting stays within FOCUS_MATCH_D of the setting it was made at, and gravity stays within POSE_STALE_DEG of the gravity it was made at.
    - The live view runs no check by itself (the lens would visibly move). The Measure UI starts one (`MainActivity.runFocusCheck`).
  - **Autofocus locked** at a calibrated setting is unchanged. The autofocus has put the peak there, within FOCUS_MATCH_D of D_cal, which is below SHARP_TOL · D_cal at any D_cal ≥ 4 D. Its own accuracy is not measured here.
  - **A photo records** `focus_check`: d_cal, peak_d, offset_d, tol_d, steps, scores, pass and reason, or null when no check applied.

Why (d)'s numbers:
- **SHARP_TOL = 0.005.** A specimen in best focus at D_s instead of D_cal is at 1000 / D_s mm instead of 1000 / D_cal mm. Its scale is off by D_cal / D_s − 1 ≈ −ΔD / D_cal. CALIBRATED claims G-SCALE-1's 0.5 %, so ΔD / D_cal ≤ 0.5 %. This is not the depth of field: a specimen that merely looks sharp can be ±0.25 D (±2.9 %) off at 8.6 D.
- **The bracket.** ±0.30 D (about ±0.6 depth of field) keeps the peak of a specimen at the calibrated plane well inside the ends. 0.06 D steps are the spacing of the G-HEIGHT-3 stack (`docs/evidence/G-HEIGHT-3/2026-12-04-bench/`), where the per-cell focus peak scattered by 0.25 mm (about 0.018 D at 116 mm). That is below the 0.043 D tolerance, so the check can resolve it. The centre-box score of the focus search is flat near its peak (`report_gs4p.json`: 13.6 at the peak, 13.5 at ±0.2 D), so the phone check reports the spread of repeated checks.
- **Limits:**
  - The check assumes the calibration target was at its own focus peak at D_cal. That holds for an in-app calibration at a focus-search peak. Requiring the check in G-SCALE-4's acceptance is a follow-up.
  - A specimen swapped under an unmoved phone at the same setting is not noticed by the live readout until the next check. A photo always checks for itself.

Negative controls, both in a unit test of the decision and on the phone: focus at infinity, autofocus not locked, and a locked focus outside (c) each give UNKNOWN; a locked or manual focus at a calibrated setting gives CALIBRATED. The unit test also checks each tier boundary: 0.02 D from a calibrated setting (CALIBRATED or APPROX) and M from the calibrated range (APPROX or UNKNOWN). Why: in the dark on 2026-12-04 the autofocus sat unlocked at 0.03 D, and the app showed "≈ 10208.0 µm/px" and a "≈ 5000 mm" bar for a specimen 118 mm away. A number that is far outside the scale's support is worse than none.

Checks of (d):
- **Unit tests** of the decision:
  - an offset of exactly SHARP_TOL · D_cal passes, and just over it fails;
  - a vertex outside the bracket, an upward parabola, or a curve whose fall is under 3 times its residual RMS, fails;
  - no check at a manual calibrated setting gives APPROX "focus not checked";
  - a passing check stops counting once the focus setting moves past FOCUS_MATCH_D, or gravity past POSE_STALE_DEG;
  - autofocus locked at a calibrated setting needs no check;
  - a sample counts only from a settled frame matched to its own result, at the result's reported focus; a frame whose result is too early, still MOVING or 0.031 D off is not counted; a bracket with only 8 of its 11 steps fails.
- **Twin:** a specimen at the calibrated plane passes and gives CALIBRATED. The negative control is the same specimen moved so that its peak lies 0.2 D from the calibrated setting: a defocused frame at the calibrated setting, which must give APPROX "not sharp".
- **On the phone, dry runs only** (`focus_check` intent; nothing is written to the calibration):
  - **Positive:** at least 10 checks at the card's focus-search peak. Report the scatter of D_peak and the share that pass; a false refusal gives "≈", the safe side.
  - **Negative control:** checks at D_cal = 0.3 D on either side of that peak must fail.
  - **Stored setting:** a photo at the stored calibration's 8.50 D, where the card is not sharp on this bench, must record a failing `focus_check`.

- **G-SCALE-3 no stale plane pose.** A plane normal stored from a calibration photo's image (`Calibration.setPose`) is stored with the gravity direction that photo recorded (`gravity_ref`, camera frame). It describes the card where it lay, so it is used only while the phone has not tilted since. At capture, the angle between the current gravity (the 500 ms mean) and `gravity_ref` is `pose_moved_deg`.
  - Up to **POSE_STALE_DEG = 0.5°**, the stored normal is used, turned as gravity turned (`plane_from` "image").
  - Beyond it, the pose is **STALE**. The plane falls back to gravity-normal, and the photo records `plane_from` "gravity" and `pose_stale_reason` "pose stale: moved X.XX°". The scale is then at most APPROX (G-SCALE-0), because the stored plane distance belongs to the stale pose: no `um_per_px` in the photo, the Measure engine refuses with the reason, and the live readout and bar show "≈".

Why 0.5°:
- **Detection.** At rest the accelerometer's per-axis scatter is about 0.01 m/s² over the 50 samples of the window, which puts the noise of the mean gravity direction near 0.01°. In the noisiest committed photo (posV, per-axis std up to 0.20 m/s² across the image plane) it is 0.16°. Between two photos minutes apart on one bench, `pose_moved_deg` was 0.07° (posV). So 0.5° is at least 3σ of the worst observed noise and 7× the observed change at rest. A false STALE costs only a "≈" instead of a number, the safe side.
- **Consequence.** A plane normal wrong by δ changes the scale at a distance r from the field centre by r · tan δ / Z. At δ = 0.5°, at the corner of the central 80 % of the photo (r = 68 mm) and Z = 118 mm (8.5 D), that is 0.50 %, G-SCALE-1's bound. So a tilt the check lets through cannot, on its own, break G-SCALE-1.

The threshold was fixed after one photo on the bench as Foad left it on 2026-12-05 had been read, only to learn whether gravity sees that move at all. It gave `pose_moved_deg` 0.72° against the stored pose, which was still applied and recorded 33.63 µm/px from `image_calibration`. The derivation above does not use that reading. But the photos of that bench were taken knowing it, so they are not a blind positive test of the threshold; they show only that the code acts on it.

Limits: gravity sees only a change of tilt. A turn about the vertical, a shift of the phone, or a card moved under a still phone leaves `gravity_ref` unchanged and is not detected. On 2026-12-05 the card turned about 90° in the frame while gravity moved 0.72°. Without gravity at capture, the stored pose is not applied (unchanged).

The pose holds no distance. `Calibration.setPose` stores only the normal and `gravity_ref`. The plane distance comes only from the heights calibrated per focus setting (`Calibration.addHeight`; applied in `Calibration.apply` within FOCUS_MATCH_D of the setting, with or without a pose). So a change of height, like the 2026-12-05 move from about 108 to 129 mm, is not a pose question. At a calibrated setting the stored distance is the one that is sharp at that setting, and a specimen 129 mm away focuses elsewhere (7.77 D on that bench), where no height applies. A test of the current focus distance against the stored one would compare a number with itself. What is left open is a specimen that is not sharp at a manual focus on a calibrated setting: that belongs to G-SCALE-0 (b), not to this gate, and is not covered here.

Negative controls, in a unit test: 0.49° gives the pose ("image", CALIBRATED at a calibrated setting); 0.51° gives STALE ("gravity", APPROX with the reason); a calibrated setting with a fresh pose stays CALIBRATED. On the phone: the bench as left on 2026-12-05, with no pose recalibration, must give STALE. False STALE from noise, on the phone unmoved: 20 photos 10 s apart (manual focus 8.50 D, 500 ms gravity windows of 50 samples), with every reading taken in turn as the reference, as a pose fitted at that moment would be. Result: the largest angle between two readings was 0.14°, and 0 of 190 pairs exceeded 0.5°.

- **G-SCALE-4 calibration in the app.** The phone alone can store a calibrated plane distance, with no computer. In Measure, at a manual focus setting D (autofocus off), the user drags segments onto a ruler in view and enters each one's known length. For drag i, with entered length L_i and the same segment measuring d_i on the current plane model at unit plane distance, the plane distance is H_i = L_i / d_i. This is the same arithmetic as the `calibrate` intent's `length_mm`, on the live stream's plane model (`PhotoSaver.planeFor`, as Measure uses).
  - **The calibration is accepted only if all of these hold:**
    - (a) at least three drags, all at one focus setting (within FOCUS_MATCH_D) with autofocus off;
    - (b) each segment is at least 300 px long in the stream it is drawn on;
    - (c) at least two different entered lengths;
    - (d) agreement: (max H_i − min H_i) / median H_i ≤ **CAL_AGREE = 1.0 %**;
    - (e) plausibility: the median within **CAL_PRIOR = 20 %** of the thin-lens plane distance at D (1000 / D · cos tilt).
  - **What an accepted calibration writes.** The calibration record gets `heights[]` = {focus_d D, height_mm = median H_i, run_id, `gravity_ref` (the 500 ms mean gravity at acceptance, camera frame), source "in_app", the drags' count and spread}. The lens record is not touched. Nothing else is written; a refused one writes nothing and says which condition failed.
  - **A dry run** evaluates (a)–(e) and reports the same numbers without writing anything.
- **After an accepted in-app calibration** (G-SCALE-0 and G-SCALE-3):
  - at D, manual focus, CALIBRATED: the readout, the bar, Measure lengths and a photo's `um_per_px`;
  - within M of D but not within FOCUS_MATCH_D, APPROX;
  - beyond M, UNKNOWN;
  - once gravity has turned more than POSE_STALE_DEG from the height's `gravity_ref`, APPROX with "pose stale: moved X.XX°" (the same function as G-SCALE-3: a height measured on this bench belongs to this pose);
  - autofocus not locked, or the focus at infinity, UNKNOWN as before.
  - On a temporary bench, the calibration is valid only for the phone's pose at acceptance; that is what the staleness check is for.
- **The plane model a calibration was measured on** (added 2026-12-05, before any saved in-app calibration on the phone). An in-app calibration is measured on the plane in use: the gravity-normal plane when the stored image pose is stale (G-SCALE-3) or absent, the image plane when a fresh pose was used. A stale image pose would otherwise take every later photo to APPROX, whatever was calibrated on the gravity plane since.
  - The saved height records it: `plane_from` "gravity" or "image".
  - A height applies only on the plane model it was measured on.
    - A **"gravity"** height is used on the gravity-normal plane, even when an image pose is stored. Whether that pose is stale or fresh, it is not used for that height. It is not deleted either, and it still applies at other focus settings. The height is CALIBRATED at its focus setting while gravity is within POSE_STALE_DEG of the height's own `gravity_ref`; past that, APPROX with "pose stale: moved X.XX°". Without gravity at capture there is nothing to check it against, so APPROX.
    - An **"image"** height is used only on the image plane: with the pose stale, APPROX as G-SCALE-3 says; with no image pose applied, APPROX.
    - A height with no `plane_from` (from a computer calibration, or saved before this clause) behaves as before.
  - **Bound on the gravity plane:** an unmodelled tilt of the card shows up as a steady trend of H_i along the drags. On the 2026-12-05 bench it was about 0.3 % (0.28–0.29 % spread in three dry runs, `docs/evidence/G-SCALE-4/2026-12-05-dry-runs/`). The spread is stored with each calibration. A "gravity" height whose stored spread exceeds **0.5 %** (G-SCALE-1's length tolerance) does not reach CALIBRATED: APPROX, with "calibration spread X.XX % over 0.5 % on the gravity plane". The 0.5 % limit is fixed here, before the saved run, and is not tuned after it.
  - A photo records the plane it used (`plane_from`) and the height it used (`calibration_height`: run_id, focus_d, plane_from, spread; null when none applies).
  - Unit tests at the boundaries:
    - gravity at 0.49° / 0.51° from a "gravity" height's `gravity_ref`;
    - a stale image pose with a fresh "gravity" height gives CALIBRATED;
    - an "image" height with a stale pose gives APPROX;
    - a "gravity" height's spread at 0.5 % / 0.51 %.

Why these numbers:
- **(b)** For a drag in the 1440 px preview at 8.5 D, 300 px is about 28 mm of the card's 50 mm ruler.
- **(d)** The end placement over ≥ 300 px allows about 0.5 % per drag at ±1 px per end. 1.0 % on the range of three drags passes that scatter and refuses one length entered 2 % or more wrong while the others are right.
- **(e)** The thin-lens distance is biased: the calibrated 107.5 mm at 8.50 D on 2026-12-04 was 4.9 % under it. So 20 % refuses unit mix-ups (inch for mm, cm for mm, half or double lengths), with margin.
- **Limits:** a length entered wrong by the same factor in every drag, under 20 %, passes (d) and (e) both. The ruler's own print error enters as it does in G-SCALE-1 (card truth). A person's drag precision is not measured on the phone: the phone checks place the ends by program.

Checks:
- **Unit tests** of the acceptance at each boundary:
  - (a) two drags, three drags, or a focus 0.03 D away;
  - (b) 299 / 300 px;
  - (c) one length, or two different lengths;
  - (d) 1.0 % passes, just over it refuses;
  - (e) 20 % passes, just over it refuses;
  - and of the tiers after a calibration, with a tilt of 0.49° / 0.51° from its `gravity_ref`.
- **On the phone, as dry runs, which write nothing:**
  - **repeatability:** three dry runs on the same ruler interval, each on its own frame. The ends sit at the ruler's tick positions found by the host in a photo of that frame's field. The spread of H is reported.
  - **negative control:** a dry run with one length entered 5 % wrong (42 mm for a 40 mm interval) must be refused under (d).
  - **positive control:** the same drags with the right lengths are accepted.
- **Saving on the phone, and the tiers after it:** this changes the phone's stored calibration. So it runs only with the owner's go-ahead, with the calibration copied aside before and restored after, and the restore checked byte for byte.

### G-HEIGHT: focus stack, extended depth of field and height map

- **G-HEIGHT-1 step.** The median height difference between the two sides of a known step, read from the app's height map, is within **max(10 % of the step, 0.1 · DOF†)** = max(10 %, **0.49 mm**) of its truth height. Why 0.1 · DOF: the precision of a focus-curve peak fitted to at least five slices per depth of field.
- **G-HEIGHT-2 flatness.** On a flat printed surface, the RMS height after plane removal is at most **0.1 · DOF†** (0.49 mm), with at least 80 % of cells reported.
- **G-HEIGHT-3 all-in-focus.** The fused image has a higher mean focus measure (modified Laplacian) than every input slice in every 4 × 4 tile that has texture (focus measure above the noise floor in at least one slice).

### G-LIVE: live view rate and latency

With focus peaking on and a preview of at least 1280 × 960 (the test phone: 1440 × 1080, as camera 0 offers no 1920 × 1440 stream; its 4:3 sizes are 1440 × 1080 and 2880 × 2160), over 60 s:

- **G-LIVE-1 rate.** Median displayed rate **≥ 0.97 ×** the camera's stream rate (30 fps: ≥ 29.0 fps), and 95th-percentile frame interval **≤ 1.2 ×** the frame period (≤ 40 ms).
- **G-LIVE-2 latency.** From start of exposure (sensor timestamp) to the display presenting the frame: median **≤ 70 ms**, 95th percentile **≤ 100 ms**. The thresholds were fixed before the first run and stand; note that two 30 fps frame periods plus one 60 Hz refresh is 83 ms, so the median threshold asks for less than that budget.
- Method: in-app counters write a CSV per run (`live_<run>.csv`); `python/holoscope/gates/live.py` reads it. Frames that cannot be matched to a present time are counted; a run where fewer than 90 % match cannot pass.

### G-TIME: capture-to-result time

On the phone, debug build (the native core is always optimised), camera 0. "Capture" runs from the shutter press to the last frame received; "result" runs from the shutter press to the saved files.

| Gate | Workload | Capture | Result | Why |
|---|---|---|---|---|
| G-TIME-1 | Photo, full resolution, 8-bit PNG with metadata | — | ≤ 2.0 s | one frame plus a lossless encode of 12 MP |
| G-TIME-2 | Focus stack, 16 slices, full resolution: fused image and height map | ≤ 3.0 s | ≤ 20 s | ≤ 6 frame periods per slice for the lens to settle; ~1 s per slice of processing |
| G-TIME-3 | Super-resolution, 8 frames, 2 × of a 2016 × 1512 crop | ≤ 1.0 s | ≤ 30 s | 8 frames at 30 fps plus pipeline depth; output is 12 MP |
| G-TIME-4 | RAW burst, 8 frames, DNG files | ≤ 0.5 s | ≤ 5 s | 8 frames at 30 fps plus pipeline depth; 8 × 24 MB written |
| G-TIME-5 | HDR, 3 exposures 2 EV apart, merged | ≤ 1.5 s | ≤ 10 s | per-frame exposure control, longest exposure ≤ 100 ms |
| G-TIME-6 | Stitching, 3 × 3 tiles already captured | — | ≤ 30 s | |

On phones without the needed capability (no RAW, no per-frame control, no manual focus), the mode either runs a documented fallback or is hidden; it never crashes.

### G-SOAK: 10-minute thermal soak

Live view with peaking for 10 minutes, with one 16-slice focus stack every minute: **no camera error, no crash, no ANR**; the median preview rate in minute 10 is **≥ 90 %** of minute 1; the battery temperature stays **≤ 45 °C**. Thermal zones, CPU frequencies and frame rate are logged every second and committed.

### G-CRASH: no crash

- **G-CRASH-1 minSdk.** On an API 21 emulator (CI), the app starts, opens the emulated camera and runs every capture mode once: no crash, no ANR. Modes the emulated camera cannot run report that and stay usable. The same test runs on API 24, 29 and 34–35 emulators.
- **G-CRASH-2 phone.** Across every phone session used for these gates, logcat has no `FATAL EXCEPTION` or ANR from the app.

### G-RAW: RAW burst

- **G-RAW-1.** 8-frame RAW bursts at full resolution: consecutive sensor timestamps step by **≤ 1.2 ×** the minimum frame duration (≤ 40 ms), and every frame's capture result carries the requested exposure and sensitivity.
- **G-RAW-2.** Every DNG opens in LibRaw (`rawpy`) with the camera's CFA pattern, the capture result's black level, the reported white level, AsShotNeutral, colour matrices and orientation.
- **G-RAW-3 denoise.** Merging N aligned frames of a static flat field gives an SNR gain of at least **0.85 · √N** over one frame on the linear data (N = 8: ≥ 2.40 ×).

### G-HDR: high dynamic range

- **G-HDR-1.** From 3 exposures 2 EV apart (4 EV spread) of a scene with both specular glare and shadow, the merged image's dynamic range (clip level over noise-floor RMS, in stops) is at least **3.0 stops** (0.75 of the spread) more than the middle exposure's, with no clipped pixel where any input frame was unclipped.

### G-LED: illumination

- **G-LED-1 interleave.** In lit/unlit interleave, at least **99 %** of 200 frames are lit or unlit as requested, judged from mean brightness, and the capture result's flash state agrees.
- **G-LED-2 ambient removal.** The lit-minus-unlit image of a static scene under steady ambient light has a residual ambient (unlit-region mean over LED-lit mean) of **≤ 2 %**.
- **G-LED-2b ambient removal, truth from torch-off frames.** Added 2026-12-04 after G-LED-2's first result, whose FAIL stands; scored once, on a fresh run. In the same interleave of a static scene under steady ambient light, the ambient left by the subtraction (frame minus time-interpolated unlit neighbours), where the LED lights the scene, is **≤ 2 %** of the LED-only signal there. The test must be able to fail: if the ambient the subtraction has to remove there is not above 2 % of the LED-only signal, the result is UNMEASURED.
- **G-LED-3 flicker.** Under mains lighting with the app's anti-flicker exposure (a multiple of the flicker period, 10 ms at 50 Hz), the frame-to-frame mean brightness of a static scene varies by **≤ 1 %** RMS over 100 frames; with a 1/300 s exposure the same scene is recorded too, to show the test detects flicker.
- **G-LED-4 levels**, only where the device offers torch strength levels: the measured brightness rises monotonically with the level and holds within **±2 %** over 60 s.

### G-STITCH: X-Y stitching

- **G-STITCH-1.** A 3 × 3 mosaic made by sliding the object under the phone: a truth length that spans at least two tiles is within **max(0.5 %, 2 object pixels)** of its truth, and the RMS seam residual of matched features after the global adjustment is **≤ 1.0 px**.

### G-MEAS: measurement tools

- **G-MEAS-1.** Line, polyline and circle measurements are within the G-SCALE-1 bound of their truth. The angle between two truth edges that are perpendicular by construction (the reticle's two arms; a grid row and column) is within **0.5°** of 90°. Truth: the card's reticle (a), grid (b) and particle circles (e), as the truth table limits them.

### G-EXPORT: export

- **G-EXPORT-1.** A 16-bit TIFF read back with `tifffile` gives the calibrated pixel size (resolution tags) within **0.1 %**, and its description carries focus distance, exposure, sensitivity, lens and scale source.
- **G-EXPORT-2.** The height map as float32 TIFF is in metres with NaN where unknown; the PLY and STL load in `trimesh`, and their bounding box matches the height map's extent within **1 %**.

### G-LIB: scan library

- **G-LIB-1.** With 200 saved items, the library opens in **≤ 1 s** and an item opens in **≤ 2 s**. Delete moves an item to the app's trash; nothing is deleted outright.

### Software gates (CI)

- **G-TWIN-1 twin agrees with the app.** The C++ writer (the app's code) and the Python twin write byte-identical capture files from the same inputs; the twin's report for each intent has the same file names, keys and default parameters as the app's (checked against a stored phone report in `python/tests/data/`).
- **G-DET-1 deterministic.** Every core algorithm gives bit-identical output with 1, 2, 4 and 8 threads, and the Vulkan path matches the CPU path within the tolerance its test states (lavapipe in CI, Mali on the phone).

## Evidence

Each gate run writes `docs/evidence/<gate>/<date>-<config>/` with the raw measurement (CSV, JSON or the crop the number was read from), the command that produced it, and a `result.json` holding `{gate, threshold, value, pass, commit, device, truth, truth_uncertainty}`. A gate is reported as **unmeasured** until such a directory exists for it. Twin runs go to `results-twin/` and never count.
