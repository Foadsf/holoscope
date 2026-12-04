# G-TIME-4 on the SM-N950F: RAW burst, 8 frames, DNG files

Build of commit 2e0e1f8, camera 0, the five default bursts `e2raw1`–`e2raw5` of the [G-RAW run](../../G-RAW/2026-12-04-cam0-4032x3024-burst8/) (reports and command there).

| | Value (5 runs) | Threshold |
|---|---|---|
| Capture: shutter to last frame received | 295.6–328.9 ms | ≤ 0.5 s |
| Result: shutter to 8 DNGs and the merge saved | 1.34–1.48 s | ≤ 5 s |

PASS. "Shutter" is the burst request (`rawBurst`); RAW mode is already on, as it is for a user who has chosen it. Configuring the RAW session (prepare included) took 0.55–0.68 s before that (prepare 0.11–0.18 s of it) and is reported separately as `configure_ms`. "Received" is when both the last frame's image and its capture result have reached the app. The result time covers 8 DNG writes of about 92 ms each and the 0.2 s merge.

The other four bursts of the same build (manual exposure, dark, after a lens move) took 274–334 ms and 1.32–1.39 s.
