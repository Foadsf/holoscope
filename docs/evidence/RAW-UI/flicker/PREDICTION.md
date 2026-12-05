# Flicker in the HDR bracket's short frames under 50 Hz light: prediction (written 2026-12-05, before any reading)

**Question:** HDR's −4 and −2 EV frames (1.25 and 5 ms at the usual 20 ms auto exposure) are shorter than the 10 ms intensity period of 50 Hz mains light. With a rolling shutter, each row then sees a different part of that period, so a modulated lamp shows up as horizontal bands and the frame mean is off the exposure ratio. How large are these effects on this desk, and how much of them survives into the merged DNG?

**When it runs:** only with mains light on the desk. A waiter probes the live view every 20 min for up to 6 h, each probe a short lock hold, using the same probe and threshold as `../2026-12-05-hdr-lit/PREDICTION.md` (mean ≥ 11). The light chip stays off. A run whose 0 EV frames average under 20 DN above black is reported as not lit and is not analysed for flicker. If the light never comes back, flicker stays unmeasured.

**The run** (one lock hold):

1. **Headless bracket:** `raw_burst --es ev -4,-2,0 --ei copies 3 --ez dng true --ez merge true --ez align true` (torch off, auto exposure held, current focus). The same code path as the UI's HDR, plus the per-frame DNGs that the row analysis needs. After pulling, this run's own frame DNGs are deleted from the app's folder.
2. **UI HDR shot:** HDR from the Photo shutter in the same light. This is the ambient-lit HDR still open from the lit-scene run, checked with the planned LibRaw check unchanged.

**Analysis:** `flicker_analyze.py`, written and self-tested before the run.

- **Method:** each copy's −4 and −2 EV frames are compared with that copy's 0 EV frame, using green row means scaled by the exposure ratio.
- **Fit:** a sinusoid at P = 10 ms / row time, fitted jointly with a quadratic trend, gives the amplitude A (relative), the best period within 0.5–2 P, and the frame-level error.
- **Control:** copy 1's 0 EV frame against copy 0's.
- **Merged DNG:** compared with its own 0 EV frame.
- **Self-test:** recovers 1 % and 5 % sinusoidal banding to within 0.05 % and finds none where there is none. A PWM lamp's squarer banding is measured by its fundamental.

**Predictions:**

1. **Detection rule:** banding counts as measured where A(−4 EV) > 3 × A(control) and A(−4 EV) ≥ 0.5 %. If it is not measured, the result is "no flicker measured with this lamp at this exposure", not "no flicker".
2. **If measured:**
   - the best period is within 10 % of P;
   - A falls with exposure, A(−4 EV) > A(−2 EV);
   - for a sinusoidal 100 Hz modulation, A(5 ms) / A(1.25 ms) = sinc(0.5) / sinc(0.125) ≈ 0.65. Predicted range 0.45–0.85 (a squarer wave moves it).
3. **Frame-level error:** |frame error| of the −4 EV frames ≤ A(−4 EV) + 1 %. The bands average out over the ~3 periods in a frame, leaving the part-period remainder.
4. **Merged DNG:** A(merged vs its 0 EV) < A(−2 EV). The short frames carry weight mainly where the 0 EV frame clips, so little banding should reach the merge.
5. **UI HDR shot:** the LibRaw check passes, as in the torch-lit run.

**Every outcome is reported with its numbers.** Neither the analysis nor the bracket is changed after the data is read. A fix (for example, HDR exposures snapped to whole flicker periods, or a bracket that keeps the short frames out of mid-tones) would come with its own prediction.
