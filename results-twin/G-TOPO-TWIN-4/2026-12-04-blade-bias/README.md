# Why the blade's shadow height reads high: results (TWIN ONLY)

The plan and criteria were fixed in `PLAN.md` (a995c00, 21:21) before any render. There were 48 renders on tuning seeds 0–9 (V0 reused for seeds 0 and 1), scored with the frozen evaluator (df51c12). The per-render rows are in `blade_bias.json`.

**Verdict: null. The bias does not reproduce on the tuning seeds,** so by criterion 1 no candidate is implicated.

- **V0 baseline:** the blade segment reads +0.011 mm on average, SE 0.011 mm (seeds 0–9). Criterion 1 needs more than 3 SE, so it is not met.
- **V1 no tilt:** blade +0.039 mm on average, a paired change of +0.028 ± 0.009 mm. Removing the tilt makes the blade read higher, not lower.
- **V2 no gap:** paired change +0.014 ± 0.011 mm. The card moves −0.039 mm as well, because the blade then lies on the card.
- **V3 matte blade:** paired change +0.00003 ± 0.003 mm, so gloss changes nothing. Control: the card is unchanged.
- **V4 paper-bright blade:** paired change −0.010 ± 0.008 mm, which is within noise. Control: the card is unchanged.

**Reading.** On ten tuning seeds the blade's mean bias is about 1 SE from zero. The +0.011 to +0.047 mm on held-out seeds 44–47 and +0.086 mm on control 51 sit at the upper end of a seed-to-seed spread with a 0.035 mm SD (the baseline SE × √10). They are not shown to be a systematic offset. The one paired effect beyond 3 SE is V1: a constant gap reads higher than the tilted one, which is the opposite of the candidate's direction. Nothing is changed, and the PASS of 44–47 stands.
