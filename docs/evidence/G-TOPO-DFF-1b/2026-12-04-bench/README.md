# G-TOPO-DFF-1b on a fresh one-build pair, 2026-12-04: FAIL

**Verdict: FAIL.** Clause (a) coverage fails (20 % against at least 30 %) and clause (b) repeatability fails (0.571 mm against at most 0.49 mm). Clause (c) calibration passes (0.97, band 0.5–2.0). G-TOPO-DFF-1's FAIL on the first pair stays on record, and on this pair G-TOPO-DFF-1 as first written fails again (RMS 11.5 mm over all valid cells).

## Order of work

1. **8e36299:** G-TOPO-DFF-1b written in `docs/gates/TOPO.md` (merged in #35), before this pair existed.
2. **20fb7c9:** k = 3.80 fixed from the first pair (`../../G-TOPO-DFF-1/2026-12-04-bench/cause/README2.md`, check 2, model A), before this pair existed.
3. **The scorer** (`topo_dff_cause.py --dff1b`, this PR) was checked on the first pair before the fresh pair was scored. It reproduces README2's information-only figures: coverage 42 %, RMS 0.690 mm, normalised SD 1.00 (`dff1b_first_pair.json`). It counts 4827 of 11 505 cells, against README2's 4826 of 11 480, because it reads the pipeline's output rather than the round-2 rerun.
4. **The fresh pair:** two stacks, `tdffc` then `tdffd`, taken one after the other of the same static bench scene. Each has 51 slices from 7.0 to 10.0 D in steps of 0.06 D, 20 ms, ISO 160 (`stack_s1.json`, `stack_s2.json`); capture took 322 s and 318 s. They were taken at 20:34–20:47 under the phone lock, in portrait with user_rotation 0 and accelerometer rotation 1 before and after.
5. **Scored once.**

## Build

- **One build throughout.** The installed app's sha256 equals the display APK's (`1cd3395e…a60fed8`), checked before the first stack. `lastUpdateTime` was 20:30:57 before and after the pair (`app_before.txt`, `app_after.txt`), so nothing was installed between the stacks.
- **Commit:** the display APK's note says it was built from main at 5cb56bf with no branch changes. The bytes match that APK; the build itself was not repeated here.
- **The install time:** the note says it was installed at 19:46, but `lastUpdateTime` is 20:30:57. Some other session reinstalled the same APK before this capture took the lock; this capture installed nothing.

## Results (`dff1b.json`)

| Clause | Criterion | This pair | First pair (information) |
|---|---|---|---|
| (a) Coverage: cells reported in both / valid in both | ≥ 30 % | **20.3 %** (2287 / 11 285): fail | 42 % |
| (b) RMS Δz over cells reported in both | ≤ 0.49 mm | **0.571 mm**: fail | 0.690 mm |
| (c) Robust SD of Δd / (k · √(σ₁² + σ₂²)), k = 3.80 | 0.5 to 2.0 | **0.97**: pass | 1.00 (circular) |

- **The common offset did not repeat.** The median Δd over reported cells is −0.002 D, against −0.028 D on the first pair. It was never fitted away; on this pair there is none to fit.
- **The spread did repeat.** Even with no offset, the reported cells disagree by 0.571 mm RMS (median |Δz| 0.366 mm), with no difference over 0.5 D. So (b) fails on the cell-to-cell scatter alone, not on an offset between stacks.
- **The calibrated σ held on fresh data.** With k = 3.80, fixed before this pair, the normalised SD is 0.97. The pipeline's own σ_fit gives 3.67, again too small by about 3.7.
- **Coverage halved.** Only 20 % of the cells valid in both stacks have a single dominant peak in both, against 42 % on the first pair. This check does not show why. The scene, settings and code were meant to be the same, and nothing here measures whether the scene or the lighting changed.
- **G-TOPO-DFF-1 as first written:** 11 285 cells valid in both, RMS 11.5 mm, normalised robust SD 9.0 (`results.json`). The multi-peak cells still jump.

## What this leaves open

- **The scatter:** the reported cells' scatter is about 1.2 times the 0.49 mm limit, with the offset gone. Neither registration (round 2, check 1), illumination nor geometry (round 1) explained it on the first pair.
- **The coverage drop:** 42 % to 20 % on what should be the same scene is unexplained.

## Reproduce

```
python python/tools/topo_stack.py --serial <phone> --prefix tdffc --lo 7.0 --hi 10.0 --step 0.06 --out <dir_c> --clean
python python/tools/topo_stack.py --serial <phone> --prefix tdffd --lo 7.0 --hi 10.0 --step 0.06 --out <dir_d> --clean
python python/tools/topo_phone.py <dir_c> --second <dir_d> --out <out>
python python/tools/topo_dff_cause.py <dir_c> <dir_d> <out> --out <score> --dff1b
```
