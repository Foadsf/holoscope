# Flicker run, 2026-12-05 13:11: NOT LIT, flicker unmeasured

The prediction is in `../PREDICTION.md`, committed before the run.

**What happened:**

- **The probe:** the waiter's first probe at 13:11 read 71.16, above the threshold of 11 (`probes.txt`), so the hold ran `flicker_run.ps1`:
  - a headless −4/−2/0 EV bracket × 3 with its frame DNGs (`report_flick.json`, status ok);
  - a UI HDR shot (`HDR_report_20261205-131221.json`, status ok).
- **The lit criterion fails:** the bracket's 0 EV frames average 3.4 DN above black at the held 20 ms and ISO 125. The committed criterion is 20 DN. By the prediction's own rule, the run is **not lit**, and its flicker numbers are not analysed.
- **The probe rule was flawed:** the probe screen came from the build installed at the time, the display build. Its auto exposure had reached 40 ms and ISO 1250 (`probe_display_build.jpg`), so its live view looked bright. The 21.8 and 2.9 the rule was built on came from screens of my builds, whose auto exposure stayed at 20 ms and ISO 80–125. The two screens are not comparable, and a later probe should measure the raw frames, not a screen.
- **An ordering error of mine:** `flicker_result.json` was produced before I applied the lit check. It is kept as a record only. With −4 EV frames at 0.6 DN above black, its numbers are noise (frame "errors" of 114–136 %) and are not a result.
- **Flicker under 50 Hz light stays unmeasured.**

**A bug this run found, fixed since:** after the headless bracket, the live view stayed at the bracket's first frame, 1.3 ms and ISO 125 (`screen_after_bracket.jpg`). The UI HDR shot after it then held 1250 µs as its auto exposure and bracketed 0.08–1.25 ms. A shot from the shutter now restores the user's controls; the fix and its phone check are in `../../2026-12-05-controls-restore/`.

**Phone procedure:**

- **Lock:** held from 13:11:17 to 13:13:26.
- **Battery:** 32.2 °C at the start, 33.2 °C at the end.
- **Rotation:** 1/0 before and after.
- **Gravity:** references at the start and end.
- **Display APK:** reinstalled at release.
- **Frame DNGs:** phone.py deleted this run's frame and merged DNGs from the app's folder after pulling them. They are not in the repo (24 MB each).
