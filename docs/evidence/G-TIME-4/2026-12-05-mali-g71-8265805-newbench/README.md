# G-TIME-4 on the new bench, build 8265805 (camera 0, 4032x3024 RAW16, Mali-G71)

The held-out run after the phone was moved (about 10:05). The predictions and thresholds were committed first, in 6d7e698 (`../PREDICTIONS-new-bench.md`), and nothing was changed after the data was seen. Reports, commands and verdicts are here (`python -m holoscope.gates.raw`, `result.json`). DNGs, captures and screencaps are not committed. The session ran 11:04-11:06 under the phone lock. App and native binaries are from 8265805, unchanged since the old bench.

## Verdict: G-TIME-4 FAIL

| burst | capture (≤ 500 ms) | result (≤ 5000 ms) | merge, Vulkan | pass |
|---|---|---|---|---|
| nraw1 | 492.0 ms | 3875.2 ms | 2009.8 ms | yes |
| nraw2 | **628.7 ms** | 3900.7 ms | 1798.0 ms | **no** |
| nraw3 | 461.0 ms | 3735.4 ms | 1846.6 ms | yes |
| nraw4 | 472.6 ms | 3748.8 ms | 1854.6 ms | yes |
| nraw5 | 462.9 ms | 3837.5 ms | 1907.9 ms | yes |

- The result time passes in every burst, at 3.74-3.90 s.
- The capture time fails in nraw2.
  - The camera delivered frame 3 after a 66 ms gap.
  - The app restarts the burst on a gap. The report says "1 restarts; restarted: gap of 66 ms before frame 3".
  - nraw2's capture ran 137-168 ms longer than the other four bursts.
  - The frame steps after the restart are 33.29-33.32 ms.
  - The merge preparation was not running at the time; it ended 626 ms before the shutter.
- None of the ten old-bench G-TIME-4 bursts with reports in this folder's siblings restarted (xraw1-5, and wraw1, 2, 4, 5 and 6). The old 521.5 ms miss (wraw6 on 5276056) had no restart.
- The gate stays as written. No re-run was made to replace nraw2.

## Validity (fixed in the predictions before the run)

- The phone lock was held throughout.
- The battery was at 38.1 °C before every burst. The limit is 40 °C.
  - The battery sysfs zone shows the same value, so the reading is real.
  - The phone was already warm from the sessions before this one. The CPU zones read 60-61 °C at the start and 65-66 °C at the end (`thermal_*.txt`); on the old bench they started at 29-30 °C.
- Gravity moved 0.085° between grav_start and grav_end (`grav_cmp.py`; the threshold is 0.5°).
- The run counts as measured.

## Predictions against the readings

| prediction | reading | |
|---|---|---|
| capture 430-500 ms in every burst | 461-492 ms, and 628.7 ms in nraw2 | missed (nraw2) |
| result 3.6-4.3 s in every burst | 3.74-3.90 s | hit |
| merge on Vulkan in every burst, 1.8-2.3 s | Vulkan in all five, 1.798-2.010 s | backend hit; time missed by 2 ms in nraw2 |
| `test_vk_merge` on the Mali: 0 mismatches; `--inject-error` gives 9 | 0 of 1,530,646; 9 | hit |
| `merge_bench` at full size: 0 differing samples | 0 of 12,192,768 in each of 3 reps | hit |
| nraw1's merged DNG equals the laptop CPU merge of its frame DNGs | 0 of 12,192,768 samples differ; one input sample changed by 1 DN gives 1 | hit |

- `merge_bench` on the phone took 1.98-2.65 s on Vulkan and 4.03-4.36 s on the CPU.
- G-RAW-1 and G-RAW-2 PASS on nraw1.

## Differences from the old bench's procedure

- The native parity and bench ran after nraw5, not before nraw1.
  - The reason: at 38.1 °C, the native bench first might have pushed the battery past the limit before the gated bursts.
  - This was decided before any burst on this bench. It moves heat away from the timed bursts and changes nothing the gate measures.
- The battery check now waits up to 3 min for the battery to fall below 40 °C before it gives up. It never had to wait in this run.

## What this covers

These readings cover this bench and this session only, with the phone warm (CPU 60-66 °C). They say nothing about other placements, scenes or temperatures. One frame gap in five bursts is a single observation, not a rate.
