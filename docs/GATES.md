# Acceptance gates

A feature is done only when its gate passes on a real phone, with the evidence committed under `docs/evidence/`. A build, a demo, an emulator run or a twin run does not count (the only exception is G-CRASH-1, which is an emulator gate by definition, and G-TWIN and G-DET, which are software gates). These gates were written on 2026-12-04, before the first evaluated run. They are never relaxed to make a result pass: fix the cause, or report the failure.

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

Each gate names its truth. A gate is evaluated only with a truth whose uncertainty (k = 2) is at most a third of the gate's tolerance; the truth's uncertainty is recorded with the result. Which of these targets are available on the bench is still open; the gates do not change with the answer, only which can be evaluated.

| Truth | Gates | Uncertainty needed |
|---|---|---|
| A new razor or utility-knife blade edge (edge radius ≪ 1 µm, straight to ≪ 1 object pixel over the measured length), slanted 2–8° to the pixel grid | G-RES | — (sharper than the camera by ≫ 10 ×) |
| A length measured with calipers (0.01 or 0.02 mm resolution): caliper jaws set to a gap, a machined part, or ruler marks checked with the calipers; a stage micrometer or a ruler with 0.5 mm marks where its certified tolerance is good enough | G-SCALE, G-MEAS, G-STITCH, G-EXPORT | ≤ 1/3 of the scale tolerance over the measured span |
| A step of caliper-measured height (gauge block, coin stack, metal plate ≥ 2 mm) on a flat, printed (textured) surface | G-HEIGHT | ≤ 0.1 mm |
| Camera sensor timestamps (`SENSOR_TIMESTAMP`, REALTIME source) and display present times (`EGL_ANDROID_get_frame_timestamps` where available, else the buffer swap), on one clock | G-LIVE | on the phone |
| `/sys/class/thermal`, `dumpsys battery`, logcat | G-SOAK, G-CRASH | on the phone |
| LibRaw (`rawpy`), `tifffile`, `trimesh` on the PC | G-RAW, G-EXPORT | — |
| Mains-lit room (50 Hz mains, 100 Hz flicker) | G-LED-3 | — |

## Gates

"Phone" means the test phone running the debug build of the commit under test, camera 0, unless a gate says otherwise. Thresholds marked † are computed from the camera's reported characteristics by `optics.py`; the SM-N950F value is shown.

### G-RES: lateral resolution

The limiting resolution R of an image is `min(f10, Nyquist of the image's own grid)`, where f10 is the frequency at which its edge MTF (ISO 12233 slanted-edge e-SFR, computed by `python/holoscope/gates/sfr.py`) falls to 0.10, converted to object lp/mm with the scale of G-SCALE-1. The Nyquist cap stops a single frame from claiming detail its pixel grid aliases.

- **G-RES-1 single frame.** The app's photo at the closest focus, field centre, both edge orientations: R ≥ **0.70 L†** = **11.2 lp/mm** (89 µm period).
- **G-RES-2 super-resolution.** The super-resolved image (2 × grid) from one handheld or stand-held burst: R_sr ≥ **1.25 × R_1**, where R_1 is the same measure on one frame of the same burst processed by the same pipeline without the multi-frame merge, **and** R_sr > L_s† (16.0 lp/mm), i.e. beyond what any single frame can record. Upper bound for reference: L_o† = 46.0 lp/mm.
- Method check: on synthetic edges of known Gaussian blur, `sfr.py` recovers f10 within 2 % (unit test).

### G-SCALE: scale

- **G-SCALE-1 calibrated in view.** After one calibration on a truth length at a focus setting, every other truth interval of at least 300 px measured at that setting, anywhere in the central 80 % of the field and in both axes, is within **max(0.5 %, 1 object pixel)** of its truth length. Includes whatever distortion correction the app applies.
- **G-SCALE-2 from focus, no reference in view.** After the one-time per-phone calibration of scale against focus distance (truth at three or more focus settings), and with the app's focus-peak search, the scale at a focus setting not used in the calibration is within **max(1.0 %, 0.2 · DOF / u)†** = **1.0 %**. Why: an object that looks sharp may lie anywhere within the depth of field, which changes the magnification by DOF/u (4.9 %); a sampled focus-curve peak locates it to a fifth of that.
- The uncalibrated scale (thin lens from the reported focal length and focus distance) is measured and reported, not gated; the app marks it "≈".

### G-HEIGHT: focus stack, extended depth of field and height map

- **G-HEIGHT-1 step.** The median height difference between the two sides of a known step, read from the app's height map, is within **max(10 % of the step, 0.1 · DOF†)** = max(10 %, **0.49 mm**) of its caliper thickness. Why 0.1 · DOF: the precision of a focus-curve peak fitted to at least five slices per depth of field.
- **G-HEIGHT-2 flatness.** On a flat printed surface, the RMS height after plane removal is at most **0.1 · DOF†** (0.49 mm), with at least 80 % of cells reported.
- **G-HEIGHT-3 all-in-focus.** The fused image has a higher mean focus measure (modified Laplacian) than every input slice in every 4 × 4 tile that has texture (focus measure above the noise floor in at least one slice).

### G-LIVE: live view rate and latency

With focus peaking on and a preview of at least 1280 × 960 (the test phone: 1920 × 1440), over 60 s:

- **G-LIVE-1 rate.** Median displayed rate **≥ 0.97 ×** the camera's stream rate (30 fps: ≥ 29.0 fps), and 95th-percentile frame interval **≤ 1.2 ×** the frame period (≤ 40 ms).
- **G-LIVE-2 latency.** From start of exposure (sensor timestamp) to the display presenting the frame: median **≤ 70 ms**, 95th percentile **≤ 100 ms** (two frame periods plus one display refresh, and three).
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
- **G-LED-3 flicker.** Under mains lighting with the app's anti-flicker exposure (a multiple of the flicker period, 10 ms at 50 Hz), the frame-to-frame mean brightness of a static scene varies by **≤ 1 %** RMS over 100 frames; with a 1/300 s exposure the same scene is recorded too, to show the test detects flicker.
- **G-LED-4 levels**, only where the device offers torch strength levels: the measured brightness rises monotonically with the level and holds within **±2 %** over 60 s.

### G-STITCH: X-Y stitching

- **G-STITCH-1.** A 3 × 3 mosaic made by sliding the object under the phone: a truth length that spans at least two tiles is within **max(0.5 %, 2 object pixels)** of its truth, and the RMS seam residual of matched features after the global adjustment is **≤ 1.0 px**.

### G-MEAS: measurement tools

- **G-MEAS-1.** Line, polyline and circle measurements are within the G-SCALE-1 bound of their truth. The angle between two truth edges that are perpendicular by construction (caliper jaw and beam, ruler edge and graduation) is within **0.5°** of 90°.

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
