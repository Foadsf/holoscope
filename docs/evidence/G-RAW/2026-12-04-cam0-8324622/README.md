# G-RAW-1/2, G-TIME-4 and G-HDR-1 on the test phone, build 8324622 (camera 0, 4032x3024 RAW16)

Reports, commands and verdicts (`python -m holoscope.gates.raw`); the DNGs are not committed. The app install time was the same before and after the runs, so every report comes from this build.

- G-RAW-1 PASS on uraw1-5: frame steps 33.27-33.33 ms, 0 warm-up frames, 0 restarts.
- G-RAW-2 PASS on all 62 DNGs (uraw1-5, unal1-2, uhdr1).
- G-TIME-4 FAIL. Capture time passes: 445-463 ms against 500 ms (the shutter now fires once the live view streams RAW; that wait is in configure_ms, 896-965 ms). Result time fails: 7.02-7.49 s against 5 s with alignment on (the default; merge 5.8-6.2 s on the phone's big cores, DNGs 2.3-2.6 s written during the merge), and 5.44-5.67 s with alignment off (unal1-2, merge 4.2-4.4 s).
- G-HDR-1 FAIL on uhdr1: dynamic-range gain 3.29 stops (3.0 required), but 5769 merged samples clipped where the short exposure was not. Cause: tiles where the middle frame is clipped and flat matched the short frame at a wrong shift. Fixed in 40f42f8 and rerun there (see 2026-12-04-cam0-40f42f8).
- The bracket uses a 5 ms base. On this phone an exposure longer than the RAW frame duration (33.3 ms) is not applied, so a 10 ms base (+2 EV = 40 ms) fails with "settings not applied".