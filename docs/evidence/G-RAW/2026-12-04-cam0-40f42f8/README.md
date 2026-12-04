# G-HDR-1 and G-RAW-1/2/3 on the test phone, build 40f42f8 (camera 0, 4032x3024 RAW16)

Reports, commands and verdicts (`python -m holoscope.gates.raw`); the DNGs are not committed. The app install time was the same before and after the runs.

- G-HDR-1 PASS on vhdr1 (1.25/5/20 ms, ISO 100, torch, two copies): dynamic-range gain 3.27 stops (3.0 required), 0 clipped merged samples where an input was unclipped. The middle frame is 6.1 % clipped.
- G-RAW-1 PASS and G-RAW-2 PASS on vraw3 (16 frames, 30 ms, ISO 200): steps 33.29-33.32 ms, 0 warm-up, 0 restarts.
- G-RAW-3 PASS on vraw3: SNR gain of the 8-frame merge 2.81 (2.40 required) at 39 % of white.
- The merge change in 40f42f8 affects only tiles whose reference is clipped, so the G-TIME-4 figures of 8324622 still stand. G-TIME-4 remains open.