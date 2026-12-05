# G-SCALE-1, x axis only: calibration card on a 15.9° tilted stand

**Earlier bench.** This run's geometry ended when the phone was moved at about 01:28 on 2026-12-05. Its pose, plane distance and fits describe this geometry only. They are not combined with captures from any later bench ([gates/SCALE2_PLAN.md](../../../gates/SCALE2_PLAN.md), "One geometry per data set").

The phone sits on its stand at 15.9° from vertical and 8.5 D manual focus, over the printed calibration card. The steel ruler on the bench rests on the card at one end, so it is neither on the card's plane nor flat. It contributed only to the lens shape fit, never to scale truth. The card's 0–50 mm scale (0.5 mm ticks) is the only truth on the measured plane, and it runs along the image x axis.

The protocol had five steps:
1. Photo A at 8.5 D.
2. A host fit of f, k1 and k2 on photo A's rulers, with gravity fixed from its metadata (`fit_calA.json`).
3. The lens stored through the `calibrate` intent (`report_cal-lens.json`).
4. The one calibration on a truth length: `calibrate` with the card's 45 mm span, which takes photo B and stores the plane distance H = 107.91 mm at 8.5 D (`report_calB.json`).
5. A separate validation photo C measured with the plane model it recorded (`report_calC.json`, `gate_scale_calC.json`).

| Model, each calibrated on the same 45 mm | max error, card intervals ≥ 300 px | rms |
|---|---|---|
| level camera, thin-lens f | 9.97 % | 4.08 % |
| gravity tilt, thin-lens f | 0.90 % | 0.23 % |
| gravity tilt, fitted f, k1, k2 (what the app records) | 0.49 % | 0.19 % |

Result on photo C: 3162 intervals, all within max(0.5 %, 1 object pixel); the worst is −0.494 % on a 12.5 mm interval. The gate stays **FAIL**: it needs both axes, and the y axis has no truth on this bench. The x-axis evidence is also not fully independent, because the card's ticks fed the lens fit (photo A) as well as the validation (photo C).
