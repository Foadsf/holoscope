# G-TOPO-DFF-1, fourth round: stopped, the temporary bench is not stable (2026-12-05)

The plan is in `PLAN4.md` (01fe9f2), with the analysis code fixed in 712bd6b and the addendum for the new geometry in 75b7e18. Only hold A1 was captured: the baseline pair, `tdffe1` then `tdfff1`, 01:35:53–01:45:47, on build cf04e75 (sha256 `762c3c…ae54a2`, the same before and after). Torch off, 20 ms, ISO 160. Luma mean 101.8 DN, p99 203 DN. Battery 32–34 °C. Portrait 0/1 before and after.

**Baseline: NOT MEASURED.** It fails the addendum's geometry check (`round4_baseline_geometry.json`). Gravity turned only 0.07° (limit 0.5°), but the second stack's middle slice is 1.45 px from the first's (limit 1 px). G-TOPO-DFF-1b is therefore not scored for it, and its depth analysis was stopped before any figure was produced.

## The bench drifts between back-to-back stacks

`tdfff1` registered against `tdffe1`, slice for slice (ECC similarity):

| Slice | 0 | 10 | 25 | 40 | 50 |
|---|---|---|---|---|---|
| Shift x / y (px) | −2.56 / +0.92 | −1.51 / −0.40 | −1.45 / −0.08 | −1.06 / −0.29 | −1.00 / −0.41 |
| Scale | 1.00051 | 1.00069 | 1.00050 | 1.00060 | 1.00059 |

- **The magnification is up by about 5–7e-4 at every slice.** At 129 mm that is the phone about 0.07 mm nearer the card, or the lens landing about 0.08 D off, four times round 1's offset between stacks.
- **The lateral shift shrinks** through the stack, from 2.6 to 1.0 px.
- **The old bench held still:** the fresh pair (`tdffc`/`tdffd`) registered within 0.3 px at the same slices.
- **Reading:** the phone was placed in this temporary position at about 01:28, seven minutes before the hold. It is still settling.
- **What would have followed:** pair A's four passes per stack would have failed the 0.3 px averaging check, and pair B the 1 px check. So holds A2, A3 and B were stopped before taking the lock; no other capture was made.

## For the record

At the new distance (about 129 mm), 0.1 · DOF = 0.1 × z² × 0.496 D / 1000 ≈ 0.83 mm (0.71 mm at the fresh pair's 120 mm). The gate stays 0.49 mm, as written.

## Next

The whole set (baseline, pair A, pair B) needs a stable bench, captured in one window of about an hour, with new prefixes. The plan, the addendum's rules and the code stand as committed. `topo_stack.py` now records torch state and luma mean and p99 in every stack, and `topo_dff_cause.py --geometry` checks each pair.

## Commit hashes after the rebase

The branch was rebased onto main on 2026-12-05 after #44 merged. The commits keep their author times; only their hashes changed: 01fe9f2 → 6946b04 (PLAN4, 01:33), 712bd6b → 35b5112 (analysis code, 01:44), 75b7e18 → df46c32 (addendum, 01:46), aba27a9 → f249736 (this record, 01:49). The hashes above are the originals, still in #46's history.
