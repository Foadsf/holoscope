# Held-out bench: paused, not measured

The orchestrator paused this set at 11:52 on 2026-12-05, to put the work into the app's Surface mode. Nothing in `PLAN.md` was scored. Every prediction P1–P10 is untested, and the DFF set is NOT MEASURED.

## What was taken

- **Build:** the display APK, rebuilt from main at 44e0aae (#52) this morning, sha256 `d28959e6…181ba18`. Every hold found this sha on the phone.
- **Discovery sweep D0** (`tdisc0`, 10:17–10:20; battery 27.7 °C):
  - The lens stops at 10.0 D. Every request above 10.0 D landed there and was dropped as a repeat, which left 25 slices.
  - 41,532 cells were valid: P2 4.25 D, median 7.15 D, P98 9.75 D. That gives the probe focus 7.14 D, at z ≈ 140 mm.
  - Luma mean 50 DN, p99 180 DN.
- **Settling probes** `tset001`–`tset090` (10:21–11:51), one lock per probe photo; the orchestrator's condition, a deviation from step 2's one hold per window. The verdict over the last 30 probes:

| Probes | Span | Max shift | Max gravity turn | Settled |
|---|---|---|---|---|
| 001–030 | 1740 s | 2.10 px | 0.141° | no |
| 016–045 | 1799 s | 2.86 px | 0.156° | no |
| 031–060 | 1728 s | 1.80 px | 0.111° | no |
| 046–075 | 1781 s | 1.15 px | 0.123° | no |
| 061–090 | 949 s | 283.8 px | 7.48° | no |

- **The last window:** the phone was moved or handled between probes 75 and 90 (a 284 px shift and a 7.5° turn).
- **Its span:** 949 s is short of the wall time. Two script faults can each produce that, and the cause was not tracked down:
  - The script fires overdue probes back to back.
  - The sensor clock resets if the phone restarts.
- **Battery:** it rose to 39.7 °C, inside the 40 °C limit.
- **Probe 091** was interrupted by the pause. Its lock was released by hand, and the settings were restored to accelerometer rotation 1, user rotation 0.

## What this says

The bench did not settle to 0.3 px within 90 min. Between 10:21 and 11:40 the largest shift over a window fell from 2.9 px to 1.15 px, and then the phone moved. Nothing here bears on the DFF predictions.
