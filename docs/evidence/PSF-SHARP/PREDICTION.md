# Sharpened Photo on the phone: prediction (written 2026-12-06, before the run)

**What is under test:** Photo's new default.

- **The merge:** RAW merges 8 frames into one DNG. The DNG is not changed.
- **The photo:** the merge is rendered at full resolution (MHC demosaic). Its luminance is sharpened against the blur measured at this focus distance: σ = 2.72 px at 8.268 D, from run 20261206-120025's right edge (`PROCEDURE.md`, `android/app/src/main/assets/psf.json`). It is saved as `photo_<run>.png`.
- **The setting:** the Sharpen chip turns the sharpening off.

**Fixed on the training edge before this run:** the right edge of the calibration capture fixed the design. That is the target 0.8σ, the 25 × 25 kernel in 4 separable terms, c = Pn / A from the image, and the bands. The held-out bottom edge has not been read on any capture.

**The run** (one lock hold, the real UI with uiautomator taps only, the build of this branch):

1. Photo tab, then camera settings. Read the format row before any tap.
2. Close the settings and press the shutter. The shot finds its focus, then the RAW burst, merge and sharpened photo follow.
3. Settings, then Sharpen off. Close the settings and press the shutter: the plain merge.
4. Settings, Sharpen back on, close.

Judged by `evaluate.py` on the two reports, their photos and their merged DNGs.

**Predictions:**

1. **Default:** with no format tapped, the format row reads "Save as RAW, on", and the Sharpen chip is on.
2. **Sharpened:**
   - the first shot's status is ok and `sharpen.applied` is true;
   - the PSF entry used (8.268 D) is within 0.5 D of the shot's focus.
3. **MTF50:** on the held-out bottom edge, the sharpened photo's MTF50 is ≥ 1.3 × the plain merge's (the second shot's photo). Both edges must sweep ≥ 1 px of phase, or this is not measured.
4. **Ringing:** on the same edge of the sharpened photo, overshoot ≤ 10 % and undershoot ≤ 10 % of the step.
5. **Time:**
   - `sharpen_ms` ≤ 3000;
   - the sharpened shot's `photo_render_ms` minus the plain shot's is ≤ 3000.
6. **The DNG is untouched:** the bottom-edge MTF50 of the sharpened shot's merged DNG is within ±15 % of the plain shot's DNG.

**Not measured by this run:** how the blur varies across the field (the PSF comes from the square near the centre), other focus distances, and other benches.

**The 1:1 crop:** the card text above the square, plain | sharpened, cut from each photo at the position of the sharpened photo's own square.
