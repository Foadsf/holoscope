# Top readouts at the pins: run 1

Phone hold on a00a28c (APK 0424ef7e…), 2026-12-05, with rotation 1/0 before and after and the display APK reinstalled. The predictions are in `PREDICTIONS.md`.

All six dumps (Live and Measure, at Auto, pin 90 and pin 270) meet all three predictions: no overlapping text nodes, everything on screen, and the Measure readout upright for the viewer (`result.json`).

- The Live status line ("Live view. The shutter saves …") was in all three Live dumps, inside the screen: at pin 90 it spanned (1025, 30)–(1145, 1092).
- By eye, at pins 90 and 270 the Measure readout reads upright beside the turned readouts (`measure-pin90.jpg`, `measure-pin270.jpg`).

Not measured: pin 180, landscape, and other modes' tabs.
