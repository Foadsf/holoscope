# Evidence

One directory per gate run, as [GATES.md](../GATES.md) fixes it: raw measurement, the command, and `result.json`. A gate with no directory here is **unmeasured**. All runs on the test phone (SM-N950F, Android 13, camera 0) unless stated.

| Gate | Status | Value | Threshold | Run |
|---|---|---|---|---|
| G-LIVE-1 rate | PASS | 30.09 fps, interval p95 37.2 ms | ≥ 29.1 fps, ≤ 40.0 ms | [2026-12-04](G-LIVE/2026-12-04-cam0-1440x1080-ae-peaking/) |
| G-LIVE-2 latency | **FAIL** | median 98.2 ms, p95 106.8 ms | ≤ 70 ms, ≤ 100 ms | [2026-12-04](G-LIVE/2026-12-04-cam0-1440x1080-ae-peaking/) |
| G-TIME-1 photo | PASS | 1.38–1.47 s (3 runs) | ≤ 2.0 s | [2026-12-04](G-TIME-1/2026-12-04-cam0-4032x3024-png/) |
| G-DET-1 Vulkan on the phone | PASS | 0 mismatches, Mali-G71 | 0 | [2026-12-04](G-DET-1/2026-12-04-mali-g71-vulkan/) |
| G-SCALE-1 calibrated in view | **FAIL** (y axis has no truth) | x: 3162 intervals, max 0.49 %, rms 0.19 %; y: none | max(0.5 %, 1 px), both axes | [2026-12-04](G-SCALE-1/2026-12-04-card-x-axis/) |
| G-RAW-1 burst timing | PASS | 9 bursts, intervals 33.26–33.33 ms, settings as requested | ≤ 40.0 ms | [2026-12-04](G-RAW/2026-12-04-cam0-4032x3024-burst8/) |
| G-RAW-2 DNG in LibRaw | PASS | 81 of 81 DNGs | all | [2026-12-04](G-RAW/2026-12-04-cam0-4032x3024-burst8/) |
| G-RAW-3 denoise | PASS | SNR gain 2.82 (8 frames) | ≥ 2.40 | [2026-12-04](G-RAW/2026-12-04-cam0-4032x3024-burst8/) |
| G-TIME-4 RAW burst | PASS | capture 0.30–0.33 s, result 1.34–1.48 s (5 runs) | ≤ 0.5 s, ≤ 5 s | [2026-12-04](G-TIME-4/2026-12-04-cam0-raw8-dng/) |

G-LIVE uses the buffer swap as the display time because this phone has no `DISPLAY_PRESENT` timestamp (EGL mask 447); the last composition start, a lower bound of the present time, is 110 ms median, so G-LIVE-2 fails for certain. The frame reaches the app about 92 ms after its sensor timestamp (exposure, 32 ms readout, ISP), before any app code runs; at a manual 8 ms exposure the median is still 87.9 ms ([A/B runs](G-LIVE/2026-12-04-ab-surface-fit/)).

Two remarks on the gate text, which stays as written: G-LIVE-2's rationale "two frame periods plus one display refresh" is 83 ms, not the 70 ms threshold; and the test phone's camera 0 offers no 1920 × 1440 stream (its 4:3 sizes are 1440 × 1080 and 2880 × 2160), so the runs use 1440 × 1080, which meets the binding "at least 1280 × 960".

[device/](device/) holds the probe of the test phone (cameras, capabilities) that every run refers to.
