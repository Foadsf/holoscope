# Measured camera choice on the test phone, functional run (not a gate verdict)

Build: this PR's app code (a later edit changed only a Javadoc comment), installed with `adb install -r` at 03:22 on 2026-12-05. Five probes ran in 9 s. The battery was at 32.6 °C, and gravity moved 0.021° between the start and end references (the probe does not depend on the geometry). Rotation was 1/0 before and after, and the display APK was reinstalled. Commands: `command.txt`.

| Run | Extras | Ranking (id, source, object pixel µm) | Opened camera's `choice` |
|---|---|---|---|
| pchoice0 | none | 2 characteristics 18.1; 0 characteristics 31.2; 1 characteristics 40.3 | 0, characteristics, 31.2, rank 0 |
| pchoice1 | `measured "0=34.2,2=54.4"`, evidence `docs/evidence/G-CAM/2026-12-05-torch-bench` | 0 measured 34.2; 2 measured 54.4; 1 characteristics 40.3 | 0, characteristics (opened before the table was stored) |
| pchoice2 | none (the camera reopened for this intent) | as pchoice1 | 0, measured, 34.2, with the evidence path, rank 0 |
| pchoice3 | `measured clear` | as pchoice0 | 0, measured (opened before the clear) |
| pchoice4 | none | as pchoice0 | 0, characteristics, 31.2 |

- **With the table.** The measured values move camera 0 ahead of the bridged camera 2, whose characteristics claim 18.1 µm. The opened camera's report then names the measured source and the evidence.
- **Without the table.** The ranking is the characteristics order. Camera 0 is opened only because camera 2 is demoted as "tried last: failed before". `rank` is the position in that tried order.
- **After the run.** The table was cleared, so the app is back in the state it started in.

The values come from the torch bench: wide 34.2 µm/px, tele 54.4 µm/px, both at about 129 mm. They are object pixels only. G-CAM-2 is UNMEASURED there, so per the G-CAM-4 method this table is not a measured winner, and G-CAM-4 stays UNMEASURED. pchoice0 is the new `python/tests/data/phone_report_probe.json`.
