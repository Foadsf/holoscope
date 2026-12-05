# A held exposure over the burst cap: run 2 prediction (written 2026-12-05, before the run)

Run 1 did not exercise the cap (`README.md`). Run 2 is on 0266874, which includes the fix for run 1's false note: a frame within 1 % of the cap is not capped. The rules are those of `PREDICTION.md`; this file adds the RAW shot and fixes the run.

**The run** (one lock hold, the real UI with uiautomator taps only):

1. Photo tab, then camera settings.
2. Exposure mode switched from auto to manual.
3. A tap at 90 % along the Exposure slider.
4. Close the settings and read the live view's readout.
5. Format HDR, then the shutter.
6. Format RAW, then the shutter.
7. Format back to Photo.

**Precondition:** the readout before the first shot is over 33.3 ms. If it is not, both shots are not measured.

**Predictions, for each of the two shots:**

1. **Report:**
   - `status` is ok, and `exposure_capped` is true;
   - `requested_exposure_us` is within 1 % of the readout's exposure;
   - `exposure_cap_us` is 30000 at `flicker_hz` 50 (33333 with anti-flicker off);
   - `exposure_us` ≤ `exposure_cap_us` and within 1 % of it (HDR's longest frame is its 0 EV frame, and RAW has no bracket).
2. **Equal EV:** `iso` = `requested_iso` × `requested_exposure_us` / `exposure_us` ± 1, unless it reaches the sensor's upper ISO. If it does, `ev_lost_to_iso_clamp` = log2(the wanted ISO / the applied ISO) ± 0.02; otherwise it is under 0.02.
3. **Frames:**
   - HDR: the 0 EV frames' `exposure_ns`, and every RAW frame's, are within 1 % of `exposure_us`;
   - every frame's `iso` equals the report's `iso`;
   - no "settings not applied" failure.
4. **Status line:** a dump during the shot shows "exposure capped, ISO raised".
5. **Hand-back:** `controls_restored` is true, and the readout after each shot equals the readout before the first. With manual exposure there is no auto exposure to drift.
