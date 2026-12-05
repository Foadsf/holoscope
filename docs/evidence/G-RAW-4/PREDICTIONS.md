# G-RAW-4 and the burst gap: predictions and thresholds (committed before any reading)

Written 2026-12-05, after the new-bench G-TIME-4 run (nraw2: a 66 ms gap before frame 3 restarted the burst, capture 628.7 ms) and before any run of this branch. Nothing below is tuned after the data is seen. A miss is reported with its numbers.

## What the restart protects, from the code

- The restart keeps G-RAW-1 true on every delivered burst: steps between consecutive frames ≤ 1.2 × the minimum frame duration, in request order, with the requested settings.
- Keeping the frames from before a gap, or waiting one more frame interval, would deliver a burst containing the gap's step, so G-RAW-1 would fail. Neither holds the guarantee.
- The current restart already keeps the frame after the gap as frame 0. A gap after j frames therefore costs j frame durations plus the gap's excess over one frame: 3 × 33.3 + 33 ≈ 133 ms for nraw2. No policy that keeps G-RAW-1 costs less.
- Defect fixed here: the restart triggered at 1.5 × the frame duration while the gate allows 1.2 ×. A step of 41-50 ms was kept and would fail G-RAW-1.
  - The bound is now one decision in one file, `python/holoscope/gates/raw_step_bound.json`: 6/5, capped at 40 ms. The restart (BuildConfig) and the G-RAW-1 and G-RAW-4 judges read it.
  - The mutation check (`mutation-check.txt`) sets the factor to 5/4, then the cap to 39 ms. Both sides move together, and only the test that pins today's value fails on each side.

## The run

Build: this branch (capture/burst-gap) at the commit that adds this file. The procedure is fixed now. It was revised before any reading (orchestrator, 11:28) to two lock holds, released in between so other sessions can interleave.

**Hold 1, the cool block.**

1. Take the lock, install the APK, then a screencap and a gravity reference (`grav_start_c`).
2. Ids `gc01`-`gc15`: fifteen 8-frame full-size bursts (`raw_burst --ei frames 8`). Each burst's DNGs are deleted on the phone once its report is read.
   - The battery must be **below 35.0 °C before the first burst**.
   - If the phone is at or above 35.0 °C when the lock is taken, the block does not start: release the lock and try later.
3. `grav_end_c` and a screencap. Rotation 1/0, display APK reinstalled, lock released.

**Hold 2, heat and the warm block**, taken no sooner than 60 s after hold 1 ends.

4. Take the lock, install the APK, then a screencap and `grav_start_w`.
5. Heat: run `merge_bench --vulkan --reps 3` (the native binary built from #60) until the CPU zone `mngs-thermal` reads ≥ 60 °C. Stop at 4 min or at a battery of 38.5 °C, whichever comes first.
6. Ids `gw01`-`gw15`, as in the cool block.
   - The CPU zone is recorded before each burst.
   - The block counts as warm only if `mngs-thermal` ≥ 55 °C before its first burst.
7. `grav_end_w` and a screencap. Rotation 1/0, display APK reinstalled, lock released.

**In both holds:**

- The battery is read before every burst. At 40.0 °C or above, that block ends there: no further burst. The report says how many bursts the block got, and only those are judged.
- Each hold stays under 20 min. A block that runs out of time ends the same way.

Validity, as for G-TIME-4:

- The phone lock is held throughout each hold.
- Gravity moves ≤ 0.5° between each hold's start and end references.
- A block outside its temperature condition is NOT MEASURED and is not judged.

## Gates

- **G-RAW-4** (docs/gates/CAPTURE.md): `--raw4` over every burst the two blocks got must pass. The unit test `BurstGapTest` must pass in CI.
- **G-TIME-4** is judged as written on each block separately (`--time4`). It is reported, not changed.

## Predictions

| quantity | cool block | warm block |
|---|---|---|
| G-RAW-4 | PASS | PASS |
| bursts with a gap restart | 0 of 15 | 1-3 of 15 |
| restarts classified app-side | — | all of them |
| median handler time per frame | 8-25 ms | 10-35 ms |
| held RAW images, peak over the block | ≤ 3 | ≥ 5 in the bursts that restart |
| G-TIME-4 capture, bursts without a restart | 440-500 ms | 440-500 ms |
| G-TIME-4 capture, bursts with a restart | — | > 500 ms |
| G-TIME-4 result | 3.6-4.3 s | 3.6-4.5 s |

The hypothesis behind them: the gap is the sensor skipping a slot when the app holds every reader buffer. The frame handler (a 24 MB copy into the native burst, on the camera thread) slows when the CPU is hot and throttled, the held images pile up, and the camera has no free buffer for the next frame.

## How the readings are read (fixed now)

- **Heat:**
  - Cool 0 and warm ≥ 2 gap restarts: consistent with heat. This is an association on 15 + 15 bursts, not a cause.
  - A gap restart in the cool block: heat is not necessary for the gap.
  - 0 and 0: not separated. With 0 of 15, the 95 % upper bound on the rate is 18 %, so this run cannot tell rates below that.
- **Mechanism:**
  - A camera-side restart (held images below 5, every handler shorter than a frame) rejects the buffer hypothesis for that restart.
  - An app-side restart supports it but does not prove it. Holding buffers and the gap could share a cause.
- The claims cover this bench, this phone and these two temperature conditions only.
