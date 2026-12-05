# G-LED-2b, its one scored run, 2026-12-05

G-LED-2b and its method (`docs/GATES.md`, `docs/gates/CAPTURE.md`) were committed on 2026-12-04 at 21:09 CET, before this run (2026-12-05 02:08 CET). This run is the fresh run that scores the gate once.

**Run.** `lled2b1`: `led_interleave` on the SM-N950F, rear camera 0, with the same settings as the G-LED-2 runs: 200 frames, period 4, 1 ms, ISO 64, linear tonemap. The command is in `command_lled2b1.txt`.
- App: the build of `capture/shake` at 3b25069. Its `led_interleave` path is the one on main since #9.
- Battery 32.3 °C. Rotation was 1 / 0 before and after, and the display APK was reinstalled afterwards (`run_log.txt`).
- The bench scene differs from the G-LED-2 runs, because the phone was rebooted and re-set in between.

**Result** (`result_lled2b1.json`; per-frame means in `frame_means_lled2b1.csv`)
- **G-LED-2b UNMEASURED.** The test could not fail: the ambient left to remove is 0.00003 of the LED-only signal (median over 97 torch-off frames), far below the 0.02 limit, so even no subtraction would pass. The residual itself is 0.00001 (90th percentile).
- Unlit frames average 0.0025 DN against 10.0 DN lit, so the room was dark at this exposure. Closing the gate needs ambient light above 2 % of the torch's light on the scene, which this bench does not have at night.
- For information only: G-LED-1 passes again (200 of 200 frames). G-LED-2's judge on this run reads 0.012 (unlit region 2.6 % of the field). That is not a re-score; G-LED-2's FAIL on its scored runs (`2026-12-04-bench2`) stands.
