# G-RAW on the SM-N950F: 8-frame RAW bursts, camera 0

Build of commit 2e0e1f8 on the SM-N950F (Android 13), camera 0: 4032 × 3024 RAW_SENSOR, GRBG, white level 1023, minimum frame duration 33.33 ms, no stall. Nine bursts of 8 frames, all judged by `python -m holoscope.gates.raw` ([command.txt](command.txt)); the phone stood on its stand over the calibration card.

| Gate | Result | Value | Threshold |
|---|---|---|---|
| G-RAW-1 timing and settings | PASS | 9 bursts, 63 intervals of 33.26–33.33 ms; every frame at the requested 19.99 ms / ISO 160 (or the run's manual setting) | ≤ 40.0 ms (1.2 × 33.33); settings as requested |
| G-RAW-2 DNG in LibRaw | PASS | 81 of 81 DNGs (72 frames, 9 merges) | all |
| G-RAW-3 denoise, N = 8 | PASS | SNR gain 2.819–2.823 per CFA channel (√8 = 2.828) | ≥ 2.40 |

- **Runs.** `e2raw1`–`e2raw5`: defaults (auto exposure locked at 19.99 ms, ISO 160; AF distance held). `e2snrA`, `e2snrB`: the G-RAW-3 pair, lens at 0 D (the card, 108 mm away, is far out of focus: a static, nearly flat field), manual 20 ms, ISO 160. `e2afmove`: defaults right after the lens was parked at infinity, to see whether a moving AF delays the burst (it did not: no warm-up frames). `e2dark`: 100 µs, ISO 100, focus 8.5 D, for the black level.
- **G-RAW-2** checks per file: LibRaw opens it at 4032 × 3024; CFA pattern; black level (LibRaw and the file's tag) equal to the capture result's, × 16 in the merge; white level 1023 (16368 in the merge); AsShotNeutral equal to the capture result's `SENSOR_NEUTRAL_COLOR_POINT`; `Orientation` 6 and LibRaw's flip; ColorMatrix1/2 and ForwardMatrix1/2 read back from the tags equal to the camera's within half a rational step; LibRaw's camera → sRGB matrix equal to the one the D65 ColorMatrix gives (rawpy does not expose the DNG matrices themselves, so this shows LibRaw uses ours). Per-file results: [gate_raw.json](gate_raw.json), [gate_raw_other.json](gate_raw_other.json).
- **G-RAW-3** method: noise of one frame = std(A₀ − B₀)/√2, of an 8-frame merge = std(M_A − M_B)/√2 (merges divided by 16), per CFA channel in the central half of the frame (1.5 M samples each), at 194–346 DN of signal. Differencing two bursts cancels the scene and fixed-pattern noise, so the ratio is the SNR gain at equal signal. Vibration would add motion to the differences and lower the gain; the accelerometer std was ≤ 0.026 m/s² in both bursts (up to 0.10 in the timing runs, which do not depend on it).
- **Black level.** The camera reports a static black level of 0 (no dynamic black level). The 100 µs dark burst ([dark_stats.json](dark_stats.json), from [dark_stats.py](dark_stats.py)) has 50–58 % of its samples exactly 0 and a median of 0 per channel, with means of 0.72–0.96 DN: the pedestal is removed before the data reaches the app and the negative half of the read noise clipped, so 0 is the right black level and the DNGs carry it. The merge of such data is biased upward in deep shadows (mean of clipped noise); see [docs/RAW.md](../../../RAW.md).
- **Timing** (G-TIME-4, its own [directory](../../G-TIME-4/2026-12-04-cam0-raw8-dng/)): shutter to last frame 274–334 ms, shutter to saved files 1.32–1.48 s.

One observation outside these runs: on the previous build (f7b17ff, same burst code) a dark burst right after the G-RAW-3 pair waited 8 frames before its settings showed in the results (capture 0.57 s); the report of that build did not yet say what those frames carried. Repeating that sequence on 2e0e1f8, which reports it (`e2afmove`: an AF burst right after the pair), gave no warm-up frames, so the cause is open.

Not committed: the 81 DNGs (24 MB each). The reports hold every number the gates use, per frame.
