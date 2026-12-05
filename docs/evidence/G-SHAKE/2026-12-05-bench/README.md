# G-SHAKE on the test phone, bench, 2026-12-05

Phone runs on the SM-N950F (rear camera 0) on its stand, app built from `capture/shake` at 3b25069. Commands in `command.txt`; judge `python -m holoscope.gates.shake --dir . --offset-runs soff4 soff5 soff6 --lucky-run slucky1 --record-run srec1 --roi 520,700,80,165 --flat 250,380,10,110` (methods in `docs/gates/CAPTURE.md`, fixed before these runs). The phone rebooted at about 21:50 the evening before, and the bench scene changed since the G-LED runs: the blade now stands vertically on the card.

**Setup**
- RAW crop x 1512, y 1072, 1008 × 1764 sensor px, the same for every burst. It holds the blade's left edge against dark wood (the edge ROI, about 1.7° off vertical) and plain white card (the flat ROI).
- ROIs are in half-resolution grid px of the first frame (y0, y1, x0, x1). They were chosen on the first frame of `soff1`, before any MTF was computed.
- Auto exposure was held at 19.99 ms, ISO 64.
- Excitation: the phone's vibrator, driven from the PC with `cmd vibrator_manager synced -f -B -d gshake waveform -r 0 <off/on ms list>` during each burst and cancelled after it. The list is an irregular 60–330 ms on/off pattern.
- Battery temperature (`run_log.txt`; the bench limit is 40 °C):

  | Runs | Battery |
  |---|---|
  | `soff1`–`soff3` | 38.3–38.4 °C |
  | `soff4`–`soff6` | 37.1–37.2 °C |
  | `slucky1` | 35.4 → 35.1 °C |
  | `srec1` | 35.1 → 35.0 °C |

- Rotation was 1 / 0 before and after each hold, and the display APK was reinstalled after each. The APK installed after the reboot matched the display APK's SHA-256.

**Runs**
- `soff1`–`soff3` are not excited, so they are not judged. Without `-B` the vibrator command blocked until its waveform ended, so it played before the burst. Their gyro norm (median 0.002–0.003 rad/s) is that of a still stand.
- `soff4`–`soff6`: 60-frame bursts, excited. Gyro norm median 0.09 rad/s and 99th percentile 0.36 rad/s, mainly about x and y (RMS 0.07–0.08 and 0.15–0.17 rad/s), with z at 0.004 rad/s.
- `slucky1`: a 30-frame burst, `lucky 8`, excited, with the measured offset loaded into the app (`shake_cal_cam0.json`, −9.0 ms; removed afterwards). The app picked frame 29.
- `srec1`: `record`, 100 frames, excited, with the live shake log `shake_srec1.csv`.

**Results** (`result_shake.json`)
- **G-SHAKE-1 FAIL.** The peak correlations pass: 0.78, 0.79 and 0.81 against ≥ 0.6. The offsets do not: −3.75, −14.5 and −9.0 ms, a spread of 10.75 ms against ≤ 2.0 ms.
  - Diagnostic, not a gate value (`shake1_diag.py`, `diag_shake1.json`): each burst's correlation curve is broad. r stays within 0.01 of its peak over about 7 ms and within 0.02 over about 17 ms, so the peak position is loosely defined.
  - The offset the other gates use is the median, −9.0 ms.
- **G-SHAKE-2 PASS.** The app's pick (frame 29) has MTF50 0.2153 against the burst median 0.1654: 1.30 × (needs 1.10 ×). The best possible is 1.32 ×, and the burst is exercised (p90/p10 1.25).
  - Caveat, not a change to the gate: the predicted blur of every frame is tiny (0.03–0.05 sensor px). At the measured offset the host picks frame 17, not 29.
  - So this pass may owe more to chance than to the gyro prediction.
- **G-SHAKE-3 FAIL.** (b) passes: the merge of the 8 least-blurred frames has noise 0.380 of a single frame's (needs ≤ 0.416). (a) fails: its MTF50 of 0.2138 is below the best single frame's 0.2185 (needs ≥ 1.00 ×).
- **G-SHAKE-4 FAIL.** The fit gives c = 0 and r = 0. Predicted blur widths are 0.03–0.04 px, while measured ESF widths are 3.75–5 px (w0 4.18 px).
  - The gyro shows image-moving rotation (x and y) of about 0.1 rad/s during the burst, yet the model predicts almost no blur.
  - Whether the gyro under-reports the vibrator's buzz or the edge widths come from something other than motion is not tested.
- **G-SHAKE-5 PASS.** All 100 frames carry a live value, the median update interval is 33.3 ms (the frame period is 33.3 ms), and Spearman ρ is 1.0 against the post-hoc prediction.
- **G-SHAKE-6 UNMEASURED.** No frame has a predicted blur of 1.5 px or more (5 are needed), so the gate is not exercised. Deconvolution stays off in the app.

**Blur model check** (off-phone, `python/tests/test_shake.py`)
- No unit error. A constant 0.1 rad/s over 10 ms at f = 3000 px gives exactly the 3.0 px of ω·t·f.
- The vibrator's rate is a buzz at about 157 Hz (the spectrum peak of the gyro in `slucky1`), not a steady turn. The image therefore moves by the angle's peak to peak, 2·f·ω/(2π·157 Hz), well under 1 px, not by ω·t·f.
  - In frame 10 of `slucky1`, the mean |ω| is 0.066 rad/s and the model's extent is 0.65 px. The constant-rate estimate would give 2.0 px.
  - The new test checks the path of a 157 Hz rate against the analytic sine path. Densely sampled, it matches within 1 %.
  - At the phone's 500 Hz gyro rate (about 3 samples per cycle), the trapezoid path loses part of the extent: 0.51 against 0.84 px in the test window. That is a real limit of the model at this rate, by a factor of about 1.7, not 50.
- G-SHAKE-4's result therefore stands as computed. The excitation moves the image by under 1 px, against static edge widths of 3.75–5 grid px, so the fit cannot find the kernel's scale. The FAIL is on record as judged.

**Scope.** The bench excitation is the vibrator's buzz at about 157 Hz, which reverses within one exposure. Hand tremor (about 4–12 Hz) is close to a steady turn within one exposure, where blur follows ω·t·f. Handheld use is UNMEASURED on the phone, because nobody is asked to hold it, so these results do not cover the low-frequency regime.

**Exposure.** Auto exposure chose 19.99 ms, but every judged burst ran at 10 ms. `CameraController.antiFlicker` on main rounds a manual exposure down to whole 10 ms periods (documented as intended), so 19.99 ms becomes 10 ms. The runs used the app's applied exposure, which is what G-SHAKE-2 asks for ("the app's default exposure").

**Geometry stability** (`geom_check.py`; the phone was moved at about 01:28, before every run here, which ran from 01:45 to 02:09)
- Gravity is 0.017° apart between `srec1` (02:00) and `lled2b1` (02:08); the tilt is 16.05°.
- The analysis scene correlates at 0.997 between 01:46 and 02:00, with zero shift.
- The first RAW frames of `soff4` (01:56) and `slucky1` (02:00) have zero shift and NCC 0.996.
- These runs predate the screencap-and-gravity rule for each run, so this check takes its place after the fact.

The DNG frames (about 3.6 MB each) are not committed. The reports, gyro logs, live shake log and judge outputs are here.
