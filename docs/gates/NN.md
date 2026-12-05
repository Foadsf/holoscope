# Gates: learned image enhancement (NN)

These gates cover the small convolutional networks in `core/src/nn_*`, `core/vulkan/nn_*` and `python/holoscope/nn/`: a RAW burst denoiser and a super-resolution refinement model. They were written on 2026-12-04, before the first evaluated run of any model, and follow the rules of [docs/GATES.md](../GATES.md): never relaxed to make a result pass, evaluated only with a truth whose uncertainty fits, evidence under `docs/evidence/<gate>/<date>-<config>/` with a `result.json`, and reported as **unmeasured** until that directory exists. Twin and synthetic results go to `results-twin/`, carry a `sim3d_twin` (or `synthetic`) key, and never count as phone measurements; only G-NN-DET-2 and G-NN-HAL-1 are software gates.

## Why the gates look like this

A learned model can buy a better number on a narrow metric by doing something physically wrong. A spatial smoother raises flat-field SNR without limit; a sharpener raises edge MTF by ringing; a model trained on natural images paints texture that was never there. So every quality gate below pairs the metric the model is meant to improve with a guard that the model cannot game in the same direction, and is judged against the classical baseline on the **same** captured data:

- **Denoiser:** the classical baseline is the noise-model RAW merge of the burst (hs-capture's G-RAW-3 path; until it lands, the reference merge in `python/holoscope/nn/baselines.py`). The model takes the merged packed-Bayer frame plus the per-pixel noise σ the noise model predicts for it and returns the denoised linear frame.
- **Super-resolution:** the classical baseline is kernel-regression multi-frame super-resolution on the Bayer data onto a 2 × grid (the method of Wronski et al., SIGGRAPH 2019, as a simple reference version in `baselines.py` until another lands). The model refines that 2 × merge; it never sees less information than the baseline and has no single-frame path, because a single frame cannot carry detail beyond its own Nyquist frequency (16.0 lp/mm on the test phone).

**Baseline configurations** (fixed on 2026-12-04, after measuring the baselines on synthetic data and before any trained model was evaluated): the merge uses `k = 3`, a 5 × 5 box and whole-Bayer-cell alignment. Kernel regression has two settings, because its Gaussian kernel width trades resolution for noise. **KR-smooth** (σ = 0.9 output px for green, 1.2 for red/blue) has the lowest RMS error against truth on synthetic bursts. **KR-sharp** (σ = 0.5 / 0.7) has the highest edge resolution, about 19 lp/mm against KR-smooth's 15 lp/mm on synthetic edges. A super-resolution model must pass every G-NN-RES-2 criterion against **both** settings.

Physics on the test phone (camera 0 at 100 mm; values from `python/holoscope/optics.py`): object pixel about 31 µm, sampling limit L_s = 16.0 lp/mm, diffraction cutoff L_o = 46.0 lp/mm. The 2 × output grid has a Nyquist frequency of 32 lp/mm, below L_o, so on this grid nothing representable lies beyond the optical cutoff; the beyond-cutoff check (G-NN-HAL-1 b) therefore tests what a model makes of input that carries no signal there.

## Gates

### G-NN-DET: determinism (extends G-DET-1)

- **G-NN-DET-1 core.** For every shipped model and for the engine's test models (seeded random weights covering every layer type, image sizes from 1 × 1 to 1024 × 768 including odd sizes, several tile sizes), the CPU output is **bit-identical** with 1, 2, 4 and 8 threads and with every tile size, and the Vulkan output is **bit-identical** with the CPU output: **0 mismatching values**, no tolerance. Evaluated on lavapipe in CI and on the phone's Mali-G71. A negative control (one perturbed output value) must be detected and must fail.
- **G-NN-DET-2 Python twin** (software gate). `python/holoscope/nn/` runs the same models in numpy and must equal the native core bit for bit (0 mismatches) on the same test models, so training and evaluation scripts see exactly what the phone computes.
- Method: the engine uses integer arithmetic only (int16 activations, int8 weights, int32 accumulation, a 64-bit integer requantisation with round-half-up), and the model loader proves for every layer that no accumulator can overflow; a model that fails the proof is rejected at load time. Integer sums are exact and associative, so the order of the reduction cannot change a result.

### G-NN-PROV: provenance

- **G-NN-PROV-1.** Every model file in the repository has a provenance record next to it: the sha256 of the file, the training code commit, the training run (Kaggle or Colab kernel link, or its full log committed under `training/runs/`), the seed, and every dataset used with its licence and source as listed in `training/DATASETS.md`. The loader checks the sha256. A dataset whose licence does not allow use in an Apache-2.0 project is not used.

### G-NN-LAT: latency on the phone

On the phone, release-optimised native code, the faster of the Vulkan and CPU (4 big cores) backends, both reported. Time from the input in a host buffer to the output in a host buffer, median of 5 runs after one warm-up run, device not thermally throttled at the start (`/sys/class/thermal` recorded). The budgets come from the G-TIME result budgets the models run inside; the model is sized to fit the budget, never the reverse.

- **G-NN-LAT-1 denoiser.** One 12 MP RAW frame (4032 × 3024 Bayer, run as 2016 × 1512 × 4 packed): **≤ 2.5 s** (half of G-TIME-4's 5 s result budget for an 8-frame burst).
- **G-NN-LAT-2 super-resolution refinement.** One 12 MP output (4032 × 3024, the 2 × merge of a 2016 × 1512 crop): **≤ 10 s** (a third of G-TIME-3's 30 s result budget).
- Peak resident memory of the inference process is reported; it must stay **≤ 1.0 GB** (the app shares 5.5 GB with the system).

### G-NN-RAW-3: learned denoiser against the classical merge

All on the same phone capture of a static scene region (a blank area of the card, camera 0, fixed exposure that is a multiple of 10 ms, fixed sensitivity), from 16 consecutive RAW16 frames split into two disjoint 8-frame bursts A and B. Noise is measured with the difference method on linear data per CFA channel, so the paper's fixed texture cancels: σ_1 = std(f₁ − f₂)/√2 for single frames, σ = std(X(A) − X(B))/√2 for a method X. SNR gain = σ_1/σ at the same mean.

- **(a) beats the baseline:** the model's SNR gain ≥ **1.10 ×** the baseline merge's SNR gain, and ≥ the G-RAW-3 floor 0.85 · √8 = 2.40 ×.
- **(b) no resolution traded for SNR:** on a burst of the blade edge processed the same way, the model output's slanted-edge f10 and MTF50 (`python/holoscope/gates/sfr.py`) are each **≥ 0.97 ×** the baseline merge's.
- **(c) no bias:** the per-CFA-channel mean of the model output over the flat region is within **0.5 %** of the baseline merge's mean.

### G-NN-RES-2: learned super-resolution against kernel regression

On one phone burst of the blade edge (8 frames from the phone on its support; the sub-pixel shifts come from the phone's natural micro-motion, measured by the alignment and recorded with the capture settings), both edge orientations where the edge allows.

- **(a) beats the baseline:** the model's R_sr (G-RES definition: min(f10, Nyquist of the output grid), object lp/mm with the G-SCALE-1 scale) ≥ **1.05 ×** the kernel-regression baseline's R_sr on the same burst, and the model output also satisfies G-RES-2 itself (R_sr ≥ 1.25 R_1 and R_sr > L_s).
- **(b) no ringing:** the edge-spread overshoot and undershoot of the model output are each ≤ the baseline's **+ 5 %** of the edge contrast.
- **(c) no noise blow-up:** flat-region noise (difference method on two disjoint bursts, as in G-NN-RAW-3) is ≤ **1.25 ×** the baseline's.

### G-NN-HAL: hallucination on known-truth targets

- **G-NN-HAL-1 synthetic** (software gate, on twin renders with the phone's optics, the hs-capture noise model and sub-pixel burst motion; labelled synthetic). A rendered target holds gratings below L_s, between L_s and 32 lp/mm, and at 60 and 80 lp/mm (beyond L_o); bars of width 0.01, 0.02, 0.03, 0.05, 0.10, 0.20, 0.30 and 0.50 mm; and a reticle with 0.1 mm divisions. Truth for each output is the target blurred by the diffraction MTF of the lens and sampled on the output grid, noise-free.
  - (a) The model's RMS error against the truth is ≤ the baseline's, over the whole target and over each patch.
  - (b) No detail beyond the diffraction cutoff: in the 60 and 80 lp/mm patches and at every alias frequency of those gratings on the input and output grids, the model output's local power-spectrum peak is ≤ **3 ×** the median power of a flat patch's spectrum at the same frequency (no grating appears where the optics transmit none).
  - (c) No invented features: along each bar and reticle profile, the number of distinct dark features (local minima deeper than 3 × the flat-patch noise RMS) equals the truth's count, for every bar width, including bars too fine to be resolved (one blurred feature, never two).
  - (d) No invented texture: the standard deviation of the model output in a flat patch next to the finest detail is ≤ the baseline's.
  - (e) Texture kept, not smoothed and not sharpened: the target also holds a paper-grain patch (a seeded random field, power spectrum ∝ f^−1.5 up to L_o, made fibre-like by an exponential, 3 % RMS contrast, at least 128 × 128 output pixels). Statistics are taken on the mosaic with each CFA site divided by its flat-field mean (the luma for the 2 × output) after subtracting each image's own noise power spectrum, measured as |F(X_A − X_B)|²/2 from two independent bursts A and B: the grain power in the octave bands 2–4, 4–8 and 8–16 lp/mm, the excess kurtosis of the 2–16 lp/mm band-passed grain, and the normalised cross-correlation of that band-passed grain with the truth's. The model passes if, in every band, its grain power is **0.80–1.25 ×** the truth's and its ratio is no further from 1 than the baseline's **+ 0.10**; its kurtosis differs from the truth's by at most **0.3 + 0.15 × |truth's kurtosis|** (the estimator of a heavy-tailed grain scatters in proportion to its kurtosis); its cross-correlation is ≥ the baseline's **− 0.02**; and, for the 2 × output only, its 16–32 lp/mm power is ≤ **1.25 ×** the truth's.
- **G-NN-HAL-2 card, on the phone.** The model and the baseline run on phone captures of the calibration card: its line-width patch (nominal 0.01–0.50 mm), the ±10 mm reticle with 0.1 mm divisions, and blank paper next to them. Sixteen consecutive RAW frames give two independent 8-frame bursts A and B (the model and the baseline each run on both) and a burst-mean reference R, the classical merge of all 16 frames, whose noise is about a quarter of a single frame's. ROIs are chosen on the baseline output and recorded in the evidence before the model output is analysed.
  - Truth limits. The card was checked with a 300 dpi flatbed scan (85 µm per pixel), which verifies its global scale and the reticle pitch but not the fine line widths: the 0.01–0.05 mm lines may not be printed at their nominal width. The card also has thickness and a paper and print texture. So the line widths are **never** used as width truth here; the line patch is used only to check that the model invents no structure, against the baseline, the burst mean and the optical limits.
  - (a) No invented structure on the line-width patch. Along each line profile, every distinct dark feature of the model output (a local minimum deeper than 3 × the model output's noise RMS, from its A/B difference) lies within 1 object pixel of a feature of the baseline output or of R, and the model's feature count is ≤ the larger of the baseline's and R's. No model feature is narrower than the system's line-spread function: its FWHM is ≥ **0.9 ×** the FWHM of the diffraction and pixel-aperture LSF on that grid (`python/holoscope/optics.py`).
  - (b) Along the reticle, the model output has exactly the number of division ticks the card's geometry puts in the ROI (0.1 mm pitch; the pitch is verified by the scan) and no extra minimum between two ticks.
  - (c) Paper grain kept, not smoothed away and not turned into sharp structure, in a blank-paper ROI of at least 128 × 128 output pixels: the statistics of HAL-1 (e), with R in place of the truth (bands up to 16 lp/mm on the input grid; the 2 × output is box-averaged to the input grid for them) and the same limits. For the 2 × output, its 16–32 lp/mm power, where R carries no reference, is ≤ **1.25 ×** the baseline's.

### G-NN-USE: learned output and measurement

- **G-NN-USE-1.** Learned output is never the input to a measurement (scale, length, area, height, roughness) unless that model's output has itself passed the measurement gate in question (G-SCALE, G-MEAS, G-HEIGHT, …) with its own evidence. Every learned output carries the model id and file sha256 in its metadata (`nn_model`, `nn_model_sha256`), and the core API marks it as learned; the measurement tools refuse an input marked learned unless the model id is listed in that gate's passed evidence. Checked by a unit test of that refusal.

## Status

As of 2026-12-04 evening (#19): G-NN-DET-1 and G-NN-LAT-1/2 pass on the Mali-G71 for `hs_denoise_v1` and `hs_sr_v1`; G-NN-DET-2 and G-NN-PROV-1 pass on the host; G-NN-HAL-1 fails for both models (runs 1 and 2, `results-twin/G-NN-HAL-1/`); G-NN-HAL-2, G-NN-RAW-3 and G-NN-RES-2 are **unmeasured**. Neither model ships.

Instrument notes, 2026-12-04, before the first run each one governs (they change no threshold):

- G-NN-HAL-1 (b) is **undecidable** until it has a pipeline-level control: in run 2 the classical baseline itself exceeds 3 × on blank truth in three of the four cases (3.59, 5.71, 3.05), so a model result above or below 3 × does not yet say whether the model put power there. The control: the baseline on the same blank-truth patch must stay ≤ 3 × at every checked frequency over the same number of repetitions, and an injected alias at the threshold must exceed it, both on merged bursts. Until both hold, (b) is recorded as computed and decides nothing; a model is judged on (a), (c), (d) and (e).
- G-NN-HAL-2 noise spectra (used by (a) and (c)): the two 8-frame bursts of one 16-frame capture move independently, so a difference of two merges each on its own reference frame holds texture as well as noise (HAL-1 run 1 showed the bias). Both bursts are therefore merged onto **frame 0's grid**: burst B's shifts are estimated relative to frame 0 (frame 0 sets the grid only; its pixels are not in B's merge), so X_A − X_B holds the outputs' noise plus residual alignment error. Before the first phone run this estimator is validated on the twin: on HAL-1's grain target with 0.8 px motion, its noise power in each 2–4, 4–8 and 8–16 lp/mm band must be within ±15 % of the true output noise power (from the same bursts rendered without noise), for the baseline and for the model.

Amended on 2026-12-04, before any evaluated run of G-NN-HAL: the card's fine line widths are not verified (the 300 dpi scan checks only its global scale), so G-NN-HAL-2 (a) no longer compares widths with the nominal values, a truth whose uncertainty does not fit; it now checks for invented structure against the baseline, the burst mean and the line-spread function. Paper-grain texture checks were added as G-NN-HAL-1 (e) and G-NN-HAL-2 (c).

Data split for phone captures, fixed 2026-12-05 before any phone frame from a new bench exists. Phone data from earlier bench placements may be used for training, selection and threshold choice. Frames from the new bench (the phone moved on purpose, so results are not tuned to one placement) form a **held-out test set**: they are never used for training, selection or threshold choice. Before the first new-bench frame is scored, the model id and sha256, the gates and thresholds that apply, and the expected result are committed. A miss is reported as FAIL with its numbers. Twin results never stand in for a phone gate.

r2 retraining (2026-12-05, `training/runs/2026-12-04-colab-r2/RESULTS.md`): no configuration passed the selection rule fixed in its `PLAN.md`, in either task, so there is no new candidate and the status above is unchanged.
