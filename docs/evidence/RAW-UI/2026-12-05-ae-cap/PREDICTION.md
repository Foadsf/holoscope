# A held exposure over the burst cap: prediction (written 2026-12-05, before the run)

**The change:** a RAW or HDR shot whose held exposure is longer than the burst can apply trades exposure for ISO at equal EV (`BurstExposure`). The cap is the burst's frame duration (33.3 ms on this phone) rounded down to whole anti-flicker half-periods (30 ms at 50 Hz). ISO is clamped to the sensor's range.

**The run** (one lock hold, the real UI with uiautomator taps only):

1. Photo tab, then camera settings.
2. Format HDR.
3. A tap at 90 % along the Exposure slider: manual exposure, well over the cap.
4. Close the settings and read the live view's readout.
5. The shutter.
6. Read the status line during the shot, then the report.

**Precondition:** the readout before the shot is over 33.3 ms. If it is not, the cap is not exercised and the run is reported as not measured.

**Predictions:**

1. **Report:**
   - `status` is ok, and `exposure_capped` is true.
   - `requested_exposure_us` is the held exposure (the readout).
   - `exposure_us` equals `exposure_cap_us`, which is 30000 at `flicker_hz` 50 (33333 with anti-flicker off).
2. **Equal EV:** `iso` = `requested_iso` × `requested_exposure_us` / `exposure_us`, rounded, unless the sensor's upper ISO clamps it. When it is clamped, `ev_lost_to_iso_clamp` equals the shortfall; otherwise it is under 0.02.
3. **Frames:**
   - every 0 EV burst frame's `exposure_ns` is within 1 % of `exposure_us`;
   - the burst does not fail with "settings not applied", which is what an 80 ms frame did before (`../2026-12-05-shutter/README.md`, HDR failed).
4. **Status line:** a dump during the shot shows "exposure capped, ISO raised".
5. **Hand-back:** `controls_restored` is true, and the readout 3 s after the shot equals the one before.
