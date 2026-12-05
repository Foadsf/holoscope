# G-SCALE-0 (d) on the phone: focus-check dry runs, the positive FAILS

The predictions (`PREDICTIONS.md`, 6fb9f15) were committed at 10:05:55, before the owner's bench move and before any reading on the new bench. The run below is on the new, held-out bench; the predictions are reported as written, misses included. The build is this branch at 5ad900f.

**Hold:** 10:15:53–10:17:21, battery 26.5–27.2 °C, rotation 1/0 before and after. The display APK was reinstalled afterwards. The calibration's SHA-256 prefix was CC40538069E8B858 before and after; nothing was written.

**Set aside:** an earlier start of this hold took the lock at 10:06:47, as the bench was being moved, and wrote one `focus_search` report at 10:06:58 before it was stopped. That report is kept aside unopened and not committed. Nothing here uses it.

## Predicted against observed

| | Predicted | Observed | |
|---|---|---|---|
| Reference: `focus_search` 6–10 D gives D_p | about 8.6 D, unless the bench moved | **6.00 D**, the range's lower end: the first step scored 17.98, the next 6.23, the rest 5.4–5.8 (`report_gs0ref.json`). D_c = 6.00 | **miss** |
| Positive: 10 checks at D_c | status ok; parabola opens downwards; SD of peak_d ≤ 0.015 D; at least 9 of 10 pass | status ok; a < 0 in all 10; peak_d 5.55–5.77 D, mean 5.709, **SD 0.062 D**; **0 of 10 pass**, all with "no focus peak within ±0.30 D of 6.00 D" (vertex at or below the bracket's lower end, and fall / RMS 1.45–2.07, under 3) | **FAIL** |
| Negative: checks at D_c − 0.30 and D_c + 0.30 | both fail | both fail: "no focus peak within ±0.30 D of 5.70 D" and "… of 6.30 D" | as predicted |
| Stored setting: manual photo at 8.50 D | the check fails (if D_p − 8.50 > 0.0425 D) with "not sharp at 8.50 D: …"; tier APPROX with "pose stale: …" first | check fails, with "no focus peak within ±0.30 D of 8.50 D" (vertex 8.26 D); tier APPROX, "approximate only: pose stale: moved 17.59°" | fail and tier as predicted; the reason text is a **miss** |
| Calibration | unchanged | unchanged | as predicted |

**Verdict: G-SCALE-0 (d)'s phone check FAILS on this bench.** The positive did not pass, and the scatter was 4× the predicted bound. No check passed, so no setting was taken to CALIBRATED wrongly: every refusal is the safe side. The positive the gate asks for, a passing check at the card's peak, is **not measured** here.

## What the numbers show (inference, not tested by a separate run)

**Not established, see `DIAGNOSIS.md`.** The first two bullets below, that the card lies below 5.4 D and near 3.2 D, are not tested. The falling brackets also fit samples scored at the lens's previous setting. The card's distance is treated as unknown, between the autofocus readings and 6 D. The bullets are kept as written.

- **Every bracket peaks at its second step and falls from there**, wherever it sits (maxima at 5.46, 5.76, 6.06 and 8.26 D, in `gs0nm`, `gs0p*`, `gs0np`, `gs0s850`). Its first step is always low (positives: 6.41–6.67 at 5.70 D, against 6.91–6.99 at 5.76 D). So over 5.4–8.8 D, the card's score falls as D rises: its best focus lies below 5.4 D.
- **The two autofocus photos** of this bench settled at 3.09 D (`report_pm1.json` on `evidence/post-move-bench`) and 3.32 D (`report_gs0fixphoto.json`). That suggests the card lies near 3.2 D (about 31 cm), outside the focus search's fixed 6–10 D range.
- **The reference's "peak" at 6.00 D** is its first step, scored high, probably on frames from the lens's previous position near the autofocus focus. On the earlier bench, `report_gs4p.json` shows the same first-step jump (10.7 at 6.00 D against 6.1 at 6.20 D), hidden there because the card's peak lay inside the range.
- **The low first sample of each bracket** fits the same cause: frames scored before the lens's first, largest move had settled.
- **Two procedure gaps, not tested here:**
  - The committed reference (`focus_search` over a fixed 6–10 D) cannot find a card outside that range, and it reports an end step as a peak.
  - The sweeps' first sample is not settled.

Neither is changed here. A fix belongs in its own commit, with new predictions, evaluated on data not yet seen.

## Fixtures

These are taken on this bench. They record the report's keys, not results.

- `report_gs0p01.json` becomes `python/tests/data/phone_report_focus_check.json`, for the twin's `focus_check` report keys.
- `report_gs0fixphoto.json` becomes `phone_report_photo.json`. It carries `image.focus_check`, which is null here, since an autofocus photo runs no check.
