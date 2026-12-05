# Super-resolution gates: classical multi-frame super-resolution

These gates cover the Super-res mode: a burst of RAW frames merged onto a 2× grid by classical shift-and-add (core `raw_sr.hpp`). No learned model is involved; the learned 2× model of [NN.md](NN.md) did not qualify and stays out of the app. The gates were written on 2026-12-05, before the first evaluated run of any of them, and follow [GATES.md](../GATES.md): a phone gate passes only on the test phone with its evidence under `docs/evidence/`, a twin result never stands in for it, and no threshold is relaxed to make a result pass.

## Method (fixed by the code at the commit that carries this file)

- **Registration**, per frame against the reference (frame 0), on half-resolution grey images (2×2 quad means): an integer offset from a SAD search one level below half resolution (±48 raw px), then a sub-pixel translation per 32×32 tile (inverse-compositional Lucas–Kanade on images smoothed twice by [1 2 1]/4, bicubic warp). A tile counts only if its own translation uncertainty along its weakest direction is at most 0.05 half-resolution pixels, so an edge alone or a flat patch, whose shift along itself is unknown, does not count. One affine map per frame is then fitted to the counted tiles by inverse-variance weighted least squares with outlier rejection. With fewer than 6 tiles the map is a translation. A map that rotates or scales by more than 2 % is refused and replaced by a translation. A frame with fewer than 4 counted tiles is left out.
- **Robustness**, per frame and reference quad: the 3×3 mean of the aligned difference against the calibrated noise model (or, without one, the differences' own robust spread) plus half the reference's local 3×3 standard deviation (aliasing allowance). Weight 1 up to 3 σ, falling linearly to 0 at 5 σ.
- **Gather**, per output pixel and colour: every raw sample within 2 raw px of the output pixel's position in each frame, weighted by a Gaussian of its distance and the robustness weight. The kernel σ is 0.55 px for green and 0.75 px for red and blue at 2 usable frames, scaled by √(2 / usable frames), and not below 0.30 and 0.42 px. Red and blue take green's detail: c = c_soft + (g_sharp − g_soft). The reference frame's own 2× upscale (bilinear demosaic, bicubic 2×) fills holes with weight 0.05.
- **Honesty test.** At 8 × 6 points over the view, the sub-pixel phase of each usable frame (its shift modulo one raw pixel, per axis "near integer" or "near half") is counted among 4 classes. The burst is labelled `gain` only if at least half of the points see at least 3 classes; otherwise `no_gain`. With `no_gain` the app saves nothing and says on screen that the frames did not move enough. Whole-pixel shifts are labelled `no_gain` even though they fill in colour (as a pixel-shift camera does), because they add no sampling phase beyond the sensor's own grid.
- **The app's comparison** is the reference frame alone through the same rendering: bilinear demosaic, bicubic 2× (`sr_<run>_single.png`). Both PNGs are rendered with one white balance, colour matrix and gain.

## Measurements

- **MTF.** Slanted-edge e-SFR (`python/holoscope/gates/sfr.py`) of the green channel of a 2× image, in cycles per raw pixel (twice cycles per output pixel). The edge line is fitted once, on a 7×7 box-smoothed copy of the burst's result: smoothing moves no straight edge, and the per-row fit on a noisy image otherwise follows its noise. That line is used for every image of the same burst (result, single-frame upscale, single-frame gather). A separate burst (the still control) fits its own line the same way. `holoscope.gates.sr.green_mtf`.
- **Controls.** An improvement counts only against the best of three controls of the same scene: the single-frame 2× upscale, the same gather run on the reference frame alone, and the same pipeline run on a burst of as many frames without motion (the still control). The still control separates resolution from noise averaging.
- **Aliasing.** Bars of period 1.6 raw px (0.625 cycles per raw pixel, above the raw Nyquist of 0.5) in a patch. A single frame can show them only at an alias (0.375). The dominant frequency of the green channel in the patch is measured with a Hann-windowed 2-D DFT (`holoscope.gates.sr.dominant_frequency`).

## G-SR-1: method check on the twin generator (not a phone gate)

`python -m holoscope.gates.sr twin` (`holoscope.gates.sr.gsr1`): analytic scenes (a slanted edge 5° off vertical, analytic texture of 64 sinusoids up to 0.9 cycles per pixel with a log-uniform spectrum away from the edge, a bar patch) through a Gaussian optical PSF of σ 0.35 raw px and each pixel's area, RGGB, with the calibrated camera-0 noise model. 512 × 384 raw px, 8 frames. 20 cases per row below. Motion kinds:
- `random`: uniform ±3 px and ±0.05° per frame (hand-tremor scale)
- `still`: no motion
- `integer`: whole-pixel shifts within ±3 px

Seeds are drawn from `1000·ISO + 7·case + kind` and were not used during development (development used seeds 0–3 and 500–900).

- **(a) Registration.** In every `random` case, the RMS distance between the fitted maps and the true motion, over a 5 × 5 grid of each frame, is at most **0.10 raw px** at ISO 100 and at ISO 800.
- **(b) Honesty.** Every `still` and every `integer` case is labelled `no_gain` (40 of 40 per ISO). At least **19 of 20** `random` cases per ISO are labelled `gain`.
- **(c) Resolution.** At ISO 100 (full scale 800 DN), the median over the `random` cases of MTF50(result) / max(MTF50 of the three controls) is at least **1.08**. In at least 18 of 20 cases the ratio is at least 1.00. At ISO 800 (full scale 400 DN) the median ratio is at least 1.00, which means no loss.
- **(d) Aliasing.** At ISO 100, in at least **18 of 20** `random` cases, the result's dominant frequency in the bar patch is within **0.03** of 0.625 cycles per raw pixel. In at least 18 of 20 `still` cases it is not. The still burst is the negative control: without new phases the true frequency cannot appear.
- **(e) Determinism.** The result is bit-identical for 1 and 4 threads. This is the ctest `test_raw_sr`, whose negative control `--still` must fail.

## G-SR-2: the phone, from the shutter (held-out bench)

Run on the test phone at the bench placed on 2026-12-05. Its frames are a held-out test set ([NN.md](NN.md), data split): nothing in the method above is changed after seeing them. The app is built from the commit that carries this file's final G-SR-2 predictions; any later change to the method needs a new gate (b-gate) and a fresh run. Battery below 40 °C, recorded with the CPU/GPU frequencies; screencap and gravity at the start and end of every run (a moved phone means NOT MEASURED). The shutter is tapped through the UI (`adb shell input tap` on the shutter in Super-res mode). The app is started with `--ez dng true` on the `super_res` action only for the host's recomputation, in a separate run of the same scene.

- **(a) Shutter to result.** From one shutter tap in Super-res mode: the screen shows progress, and the burst completes with a report (`report_<run>.json`, action `super_res`).
  - With `gain`, `sr_<run>.png` and `sr_<run>_single.png` are saved, the gallery lists the result, opens it, and its switch shows the single frame and back (screencaps).
  - With `no_gain`, nothing is saved and the screen says why (screencap).
  - `shutter_to_saved_ms` is at most **30 000**.
- **(b) Resolution, where a straight high-contrast edge is in view.** For a run labelled `gain`: MTF50(result) / MTF50(single-frame 2× upscale) is at least **1.10**, and MTF50(result) / MTF50(still control) is at least **1.00**. The still control is the same pipeline on a burst without excitation, recomputed on the host from its DNGs with the same core. The edge ROI is chosen on the still control's reference frame before any MTF is computed. If no such edge is in view, (b) is UNMEASURED, not passed.
- **(c) Honesty on the stand.** A burst without excitation, with the phone untouched on its stand, is labelled `no_gain` and saves nothing. This is the expected and correct result for a still phone, and it is checked from the shutter like (a).

### Motion source on the stand (exploration, not counted)

A phone on its stand gives the burst no sub-pixel motion, and nobody is asked to hold it. The vibrator's 157 Hz buzz averages out over a 20–30 ms exposure (G-SHAKE bench evidence: merge offsets 0, scene unshifted). Hypothesis: with the torch on and an exposure of 1 ms or less, a fraction of the 6.4 ms buzz period, each frame freezes the buzz at a random phase, so it lands at a different displacement with little blur. Before any capture, this procedure fixes how that is checked. Its runs only answer "does the source exist"; none counts for G-SR-2, and nothing in the method above is changed by them.

- **Runs**, from action `super_res` with `--ei frames 16 --ei exposure_us 1000 --ei iso I --ez torch true --ez dng true`:
  - `sra0`: still, no vibrator.
  - `sra1`: excited, with the vibrator on from before the intent until the report is written, then cancelled. The command is `cmd vibrator_manager synced -f -B -d srmotion waveform -r 0 50 1000`.
  - `sra2`: still again, after `sra1`.
  - I starts at 800. If `sra0`'s frames clip (clipped fraction > 1 %) or their mean above black is below 40 DN, I is changed once (halved or doubled) and `sra0` is repeated before `sra1`.
- **Geometry**, because the vibrator could nudge the phone on its stand. `sra0`'s and `sra2`'s reference frames are registered with the same core (`holoscope.gates.sr motion --after sra2`). If they differ by more than **1.0 raw px** at the crop centre, the phone moved: the check is NOT MEASURED and the move is reported. Screencaps are taken at the start and end of the hold but stay out of git, since they show the screen.
- **Measures** (`python -m holoscope.gates.sr motion --dir <run dir> --still sra0 --excited sra1`):
  - The spread: the RMS distance of the frames' registered shifts at the crop centre from their mean, in raw px.
  - The sharpness ratio: the median over frames of the 2×2-grey gradient energy of `sra1` over that of `sra0`.
- **The source exists** if `sra1`'s spread is at least **0.25 px** and its sharpness ratio is at least **0.8**.
- **(b) If it does not**, the same two runs are made with the optical image stabiliser toggled between frames instead of the vibrator. That needs an app change, committed with its own procedure before it runs.
- **(c) Whichever source works**, its acquisition procedure and the G-SR-2 predictions are committed before the counted runs, which use fresh captures. If neither works, the phone evidence for G-SR-2 is (a) and (c) on the `no_gain` path.

### Predictions for the 2026-12-05 hold (committed before it)

There is one hold of at most 10 minutes, with the app built from the commit that carries this section.
- **Check (a):** `sra0`, `sra1`, `sra2` as above. My expectation for `sra1`'s spread is about 0.2 px: half the G-SHAKE extent of roughly 0.65 px, scattered randomly. Whether it reaches 0.25 px is open. This check is exploratory, so no pass or fail is predicted.
- **Shutter run `srs1`:** a uiautomator tap on the Super-res tab, then one on the shutter. The phone is still on its stand, with no vibrator, at the held auto exposure. Predicted:
  - The report has action `super_res`, status `ok` and verdict `no_gain`.
  - No `sr_` PNG is saved.
  - The screen says the frames did not move enough.
  - `shutter_to_saved_ms` is at most 30 000.
  - A `gain` verdict here would be a FAIL of G-SR-2 (c).
- **Not measured this round:** G-SR-2 (b) MTF, and the counted gain path on the phone.

The mode is turned on (`SuperRes.ENABLED`, which makes `setModeAvailable(SUPER_RES)` true on a RAW camera) once two things hold, whether or not a stand-side motion source exists:

- G-SR-1 passes.
- The phone's `no_gain` path from the shutter works: G-SR-2 (a) with `no_gain`, and (c).

A handheld user's own tremor supplies the motion, and the mode's hint says plainly that it needs slight hand motion and reports no gain on a stand. G-SR-2 (b) is reported as measured, or as UNMEASURED with its reason.
