# G-TOPO-DFF-1, fourth round: two fresh pairs, one variable each (plan, written before any capture below)

Round 3 left two open causes:

- **Scatter:** on cells reported in both stacks it is 0.56–0.57 mm against 0.49 mm. Focus-measure noise is the one candidate left; σ's model underestimates the curve noise by about 3.8 ×.
- **Coverage:** it fell with scene brightness and contrast.

Two fresh pairs each change one variable from the fresh G-TOPO-DFF-1b pair (`tdffc`/`tdffd`: torch off, 20 ms, ISO 160, one photo per slice, 51 slices from 7.0 to 10.0 D in steps of 0.06 D). Each pair is scored on G-TOPO-DFF-1b as written, and that verdict is reported apart from the cause analysis below. Nothing is tuned. Each pair is captured once and analysed once.

## Capture rules (both pairs)

- **Lock:** under the phone lock, each hold under 20 minutes, taking turns with the other sessions.
- **Before each hold:**
  - the installed APK's sha256 is recorded and must equal the display APK's (`1cd3395e…a60fed8`). If it does not, the hold captures nothing and is retried later; this session installs nothing over another session's build.
  - battery temperature below 40 °C;
  - settings recorded.
- **On release:** accelerometer rotation 1, user rotation 0.
- **Lighting recorded in every stack:** torch state, exposure and ISO, and the luma mean and 99th percentile in 8-bit DN (`topo_stack.py`, `stack.json` → `lighting`).

## Pair A: focus-measure noise (N = 4 frames per slice)

- **Settings:** the fresh pair's, torch off, 20 ms, ISO 160.
- **Frames:** the photo intent takes one frame per request, and `raw_burst` would change the pipeline to RAW, a second variable. So each stack is four complete passes over the same 51 slice requests through the same photo intent, averaged per slice.
- **Order:** stack A1 is passes `tdffe1`–`tdffe4`, stack A2 is passes `tdfff1`–`tdfff4`. Hold k captures `tdffek` then `tdfffk`, for k = 1–4. The two stacks of each hold are taken back to back, as the fresh pair was.
- **Averaging** (`topo_stack_average.py`):
  - Each pass is first registered to pass 1 at the middle slice. Every pass must lie within 0.3 px of shift and 2e-4 of scale, about 0.03 D of landing difference.
  - If any pass fails, pair A is not scored at N = 4, and that is reported.
  - Per slice, the four lumas are averaged in float and rounded to 8 bits.
- **Image noise:** the temporal SD per pixel over the four passes at the middle slice is reported, as a check that averaging lowered it. It is an upper bound, because it includes the landing differences between passes.
- **N = 1 control:** the pair (`tdffe1`, `tdfff1`), captured back to back in hold 1, analysed the same way. Its G-TOPO-DFF-1b figures are information only.

**Cause analysis, criteria fixed now.** RMS₄ and coverage₄ are pair A's G-TOPO-DFF-1b clause (b) and (a) figures at N = 4. RMS₁ and coverage₁ are the N = 1 control's.

- **Noise is the floor:** RMS₄ ≤ 0.6 · RMS₁ (pure noise predicts 0.5 ·) and coverage₄ ≥ coverage₁ + 5 points.
- **Noise contributes:** RMS₄ ≤ 0.85 · RMS₁, but the floor clause is not met.
- **Noise ruled out:** RMS₄ ≥ 0.9 · RMS₁.
- **Otherwise inconclusive.**
- **Check on the cell set:** the same ratio is also computed over the common cells, those reported in both stacks at both N = 1 and N = 4. If that ratio falls in a different one of the three categories above, the outcome is inconclusive.

## Pair B: light and contrast (torch on, N = 1)

- **Exposure rule, fixed now:** one test photo per setting at 8.5 D, torch on, tried in this order: (20 ms, ISO 160), (10 ms, ISO 160), (10 ms, ISO 100), (10 ms, ISO 50). The first setting whose luma p99 is at most 230 DN, with at most 0.1 % of pixels at 255, is used. Exposures stay multiples of 10 ms for 50 Hz mains. If none qualifies, pair B is not taken.
- **Test photos** (`tdffbx-*`) are not analysed.
- **Stacks:** `tdffg` then `tdffh`, back to back in one hold, at the chosen setting with the torch on. Battery temperature is checked before each stack; at 40 °C or above, capture stops.

**Cause analysis, criteria fixed now.**

- **Prediction:** pair B's single-peak share of valid cells (mean over its two stacks) is predicted from its own contrast distribution. Each cell's ln(peak / min) is binned on round 3's pooled deciles (edges 0.2674, 0.3748, 0.4302, 0.4879, 0.5506, 0.6256, 0.7298, 0.8970, 1.1316, 1.3423; below the first edge counts in the first bin, above the last in the last). Each bin is weighted by round 3's within-bin share, the mean of the first and fresh pairs: 0.0048, 0.0071, 0.0094, 0.0113, 0.0183, 0.0278, 0.0925, 0.3735, 0.6694 and 0.5187.
- **The coverage–contrast link holds** if pair B's median contrast is above the fresh pair's (0.58) and its actual share is within 5 points of the prediction.
- **The link fails** if the median contrast rises but the share stays within 2 points of the fresh pair's (13.3 %) or below it, or if the actual share misses the prediction by more than 10 points.
- **Otherwise inconclusive.**
- **Torch confound:** the torch also changes the shading and adds glints, so a rise in contrast here is light level plus geometry, not light level alone.

## What is reported

- G-TOPO-DFF-1b (a), (b) and (c) for pair A at N = 4 and for pair B, each a fresh pair, each with its verdict.
- The cause criteria above, with the build sha, settings and lighting of every hold, and any hold that captured nothing. Null results are reported as they come.

## Addendum, 2026-12-05 01:47: new geometry, a same-session baseline, and a one-hour window

Written after hold A1 (01:35:53–01:45:47) and before any later hold. The phone was moved at about 01:28 to a temporary position (focus about 7.77 D, 129 mm; the card turned about 90°; level 16.2°), so all of this round's data are in the new geometry. Comparisons with the earlier pairs are confounded and are not made.

- **Three pairs, each scored on G-TOPO-DFF-1b on its own:**
  - **Baseline:** N = 1, torch off, 20 ms, ISO 160. This is the N = 1 control already defined above, (`tdffe1`, `tdfff1`), captured back to back in hold A1.
  - **Pair A:** N = 4, the same lighting.
  - **Pair B:** torch on, N = 1.
- **Pair A versus the baseline:** the criteria above, with RMS₁ and coverage₁ from the baseline.
- **Pair B versus the baseline,** replacing pair B's criteria above:
  - The contrast bins are the deciles of the baseline's contrast, pooled over its two stacks. The baseline's own within-bin single-peak shares predict pair B's share from pair B's contrast distribution (below the first edge counts in the first bin, above the last in the last).
  - **The link holds** if pair B's median contrast is above the baseline's in both stacks, and its share is within 5 points of the prediction.
  - **The link fails** if the contrast rises but the share is at most the baseline's + 2 points, or if the share misses the prediction by more than 10 points.
  - **Otherwise inconclusive.**
- **Build:** the display APK was replaced at 21:03 (2026-12-04) by a build of main at cf04e75, sha256 `762c3c…ae54a2`. That is what was installed at 01:35:45 and what hold A1 used, not the `1cd3395e…` written above. Every hold must find this sha.
- **Schedule:** hold A2 captures `tdffe2`, `tdfff2` and `tdffe3`, and hold A3 captures `tdfff3`, `tdffe4` and `tdfff4`, each under 20 minutes. Hold B follows, with 60 s between holds. If any hold cannot start by 02:40, about an hour after the set began, the set stops there, and any pair not finished is NOT MEASURED.
- **Geometry check per pair:**
  - Every hold from A2 on takes a screencap at its start and end.
  - The gravity vector is taken from the photo reports of the pair's first and last slices; it must not turn by more than 0.5°.
  - Each stack's middle slice must register to the pair's first stack's middle slice within 1 px of shift (pair A's averaging check of 0.3 px also applies).
  - If either check fails, the pair is NOT MEASURED.
  - Hold A1 took no screencaps, so the baseline rests on gravity and registration alone.
- **For the record:** 0.1 · DOF is recomputed at the new distance. The gate stays 0.49 mm, as written.
