# G-LED on the test phone, bench, 2026-12-04

Phone runs on the SM-N950F (rear camera 0) at the bench, app built from `capture/led-interleave` at c47b0e1 (rebased onto main 33f55c5). Commands in `command.txt`; judge `python -m holoscope.gates.led` (methods in `docs/gates/CAPTURE.md`, fixed before this first evaluated run). Battery 44.4 °C at the start; these gates are not latency measurements. The room was lit, but dimly at the torch exposure: unlit frames average 0.47 DN at 1 ms, ISO 64.

Runs:
- `ledA1`: `led_interleave`, 200 frames, period 4, 1 ms, ISO 64, linear tonemap.
- `ledB1`: the same without an explicit exposure, which holds the last result's exposure. That was `ledA1`'s 1 ms / ISO 64, so `ledB1` is a replicate, not an ambient-matched run.
- `flk10`: `record`, 100 frames, 10 ms (one 100 Hz period), ISO 400, anti-flicker on.
- `flk300`: the 1/300 s control, 3.333 ms, ISO 1200, anti-flicker off.
- `ledprobe1`: `probe`, for `device_ledprobe1.json`.

Results (`result_ledA1_flk.json`, `result_ledB1.json`; per-frame means in `frame_means_*.csv`):

- **G-LED-1 PASS.** 200 of 200 frames match the requested state in both runs (needs 99 %). The two-level split and the reported flash state both agree with the request on every frame. Lit frames average 11.8 DN, unlit 0.47 DN, and lit frames recur every 4.
- **G-LED-2 FAIL.** The residual is 0.0369 (`ledA1`) and 0.0381 (`ledB1`) against a limit of 0.02, by the unlit-region method: 11 % of the field is below 2 % of the LED-only 99th percentile.
  - Diagnostic, not a gate value (`led2_diag.py`, `diag_led2_*.json`): the LED's own light in that region is 3.26 % and 3.17 % of its mean in the LED-lit region. The region admits pixels up to 2.15 DN of LED-only signal against a 38.7 DN lit-region mean.
  - The same subtraction applied to clean unlit frames leaves 0.035 % (90th percentile, 97 frames) in either region.
  - The likely cause: the method's "unlit" region still receives torch light, so the residual mostly measures that light rather than ambient left over. This is a hypothesis from the diagnostic, not a changed gate. The gate result stays FAIL.
  - The ambient was also too dark at the torch exposure for this run to test ambient removal under strong ambient light.
- **G-LED-3 UNMEASURED.** The judge returns not passed because the control does not detect flicker. Its frame-mean RMS is 0.016 % and its 100 Hz row-band amplitude 0.026 %, at 43.9 DN of ambient. The room light did not flicker, so the run cannot show that the anti-flicker exposure removes flicker.
  - The 10 ms run's own RMS is 0.58 %, within the 1 % limit. Almost all of it is a settling ramp from 43.2 to 44.8 DN over the first 12 frames; frames 50–99 vary by 0.01 %.
  - Closing this gate needs a run under mains-flickering light.
- **G-LED-4 not applicable.** `torch_strength_levels` is 1 in `device_ledprobe1.json`: the camera offers no torch strength levels.

The phone lock was held for the runs only. Rotation was 1 / 0 before and after, and the display APK was reinstalled afterwards (`run_log.txt`).
