# G-CAM on the temporary bench of 2026-12-05 (card about 129 mm from camera 0, focus 7.77 D), torch-lit

Build: capture/cameras at 01fefb5 (stream set 3 for camera 2). The room was dark, so the judged hold (02:50:16) lit the card with the phone's torch: a camera 0 RAW burst (`cwraw2`: 4 frames, 2 ms, ISO 100, focus 7.77 D, torch reported on) and a camera 2 record through the bridge (`ctele2`: 10 frames of the single 1440x1080 YUV stream, torch on). The battery was at 28.1 °C at the start and 28.0 °C at the end. Rotation was 1/0 before and after the hold, and the display APK was reinstalled. Commands: `command.txt`. Analysis: `python gcam_bench.py RUN_DIR OUT_DIR`, then `python -m holoscope.gates.cam --wide wide.json --tele tele.json --out result.json`. The DNGs and captures are not committed.

An earlier hold at 02:48 (`cprobe1`, `cwraw1` at the app's exposure, `cwide1`, `ctele1` without the torch) gave noise-dominated frames in the dark room. Only `cprobe1` is used here, for G-CAM-4 (the probe does not depend on the geometry).

## Geometry

Thresholds, fixed before the reference numbers were computed: gravity moves ≤ 0.2°, scene shift ≤ 2 px, low-passed NCC ≥ 0.95. Gravity moved 0.053° between the start and end references (tilt 15.97°). The reference frames were taken without the torch and are black (mean 0.5 and 0.3 DN), so their NCC (0.86 low-passed) measures noise and the scene test cannot be evaluated on them. Their shift is 0. Within the runs, the RAW frames 1 and 4 match (NCC 0.999, shift 0) and the tele frames 1 and 10 have shift 0. The geometry is taken as unchanged on gravity and the in-run checks. The scene criterion is not met as written, because it was not evaluable.

## Scales

- Wide: **34.2 µm per full-resolution px** at the blade's centre, from the card's millimetre scale (78 ticks at 0.5 mm, cubic fit, RMS 0.09 px). The scale varies across the blade, from 36.2 to 32.2 µm/px: the card is strongly inclined to the sensor. Only the horizontal scale is measured. The h edge's lp/mm assumes the same vertical scale. G-CAM-2's ratio does not depend on either, because both cameras use the same card scale.
- Tele: **0.629 camera-2 px per full-resolution wide px** (template match of the tele frame over the blurred wide image, peak NCC 0.56; the torch lights the scene differently from the two viewpoints). This gives **54.4 µm/px**. On bench 2 (2026-12-04, 108-120 mm, ambient light) the match gave 0.65. `wide_vs_tele.png` shows the matched wide crop beside the tele frame: the dark printed square, the card's line and the pin's head line up.

## Edges (`edges.json`)

| Edge | Camera 0, full-res RAW f10 / MTF50 (cy/px) | Camera 2 f10 / MTF50 (cy/px) |
|---|---|---|
| Blade, left (v) | 0.258 / 0.100 → **7.5 lp/mm** | no edge: blade 4 % darker than the card (0.67 ± 0.04 DN on 16.8; 77 % in the wide) |
| Blade, top (h) | 0.203 / 0.117 → **5.9 lp/mm** | not separable: the card's printed line is 13 tele px above it, inside the blur |
| Printed square, right (v) | 0.081 / 0.046 → 2.4 lp/mm | 0.025 / 0.014 → 0.45 lp/mm |
| Printed square, bottom (h) | 0.038 / 0.013 → 1.1 lp/mm | 0.021 / 0.011 → 0.38 lp/mm |

The full-resolution RAW is measured with its four CFA phases balanced on the plain card. The half-resolution grey image agrees on the blade's top edge (0.398 cy per half px against 2 × 0.203). On the blade's left edge it reaches Nyquist. That edge has a dark rim from the blade's bevel, which lifts the e-SFR, and it does the same in both grids. The printed square lies farther up the inclined card and is softer in both cameras. The tele frame is defocused: its square-edge f10 of 0.021-0.025 cy/px corresponds to a Gaussian blur of about 14-16 px, as on bench 2. The tele's noise (1.4 DN on a 16 DN mean) lets esfr's orientation test be decided by noise, so the tele edges are measured after a 3 px 1-D Gaussian along the edge, which leaves the profile across it unchanged.

## Verdicts

- **G-CAM-1: not passed.** µm/px is measured (54.4, through the wide's ruler and the scale match). The focus was not swept at this bench; on 2026-12-04 the bridge ignored AF, 10 D and 0 D. Whether the card is inside the focus range is not established: the frame is defocused at whatever focus the HAL applied. The tele's blade e-SFR could not be measured (above).
- **G-CAM-2: UNMEASURED.** The gate compares the cameras on the same blade edge, and the tele frame has no blade edge in either orientation under the torch (`result.json`: no orientation measured on both). The camera-0 side is measured: 7.5 lp/mm (v) and 5.9 lp/mm (h). As supplementary information only, not the gate's edge: on the printed square's edges, seen by both cameras, the tele reaches 0.19 (v) and 0.34 (h) of the wide's limiting resolution. Inference, not a measurement: the tele's f10 is set by its 14-16 px blur, whatever the target. On the blade it would be about 0.02 cy/px, or 0.4 lp/mm, against the wide's 5.9-7.5. A rerun with the room lit, where the blade is dark against the card from both viewpoints, can measure it without moving anything.
- **G-CAM-3: withdrawn** (front camera out of scope, 2026-12-04).
- **G-CAM-4: UNMEASURED.** It applies only when G-CAM-2 finds a camera that out-resolves camera 0, and G-CAM-2 found none on the blade. The app opened camera 0 (`report_cprobe1.json`). It got there by elimination, not by measurement: its characteristics ranking puts camera 2 first, on the bridge's claimed 18.1 µm object pixel at closest focus. That claim is contradicted by the measured 54.4 µm/px at 129 mm, which is still about 42 µm/px scaled to the claimed 100 mm closest focus. Camera 2 was "tried last: failed before" because it accepts no default stream set. The report does not yet say that the choice is characteristics-based.
