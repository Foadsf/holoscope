# G-SCALE-4: a calibrate intent while the camera is refused still ends with a report

After the rebase onto #52 (camera stays open, reopen on an intent, action timeouts), the in-app calibration's intent path was checked against the camera service refusing the app. The method is #52's G-UX-17 run 3: `cmd media.camera set-uid-state io.github.foadsf.holoscope idle` makes the camera service refuse the app, and `cmd media.camera reset-uid-state io.github.foadsf.holoscope` ends that. All calibrate intents were dry runs with the segments of `../2026-12-05-dry-runs/` (focus 8.62 D). The calibration file read the same bytes before and after (SHA-256 prefix CC40538069E8B858). Battery 27.8 °C; rotation settings 1/0 before and after; the display APK was reinstalled afterwards.

| Run | Camera | Status | Report written (logcat) | Note |
|---|---|---|---|---|
| `report_gs4r0.json` | available | ok, accepted | 08:00:52.029 | H 108.10 mm, spread 0.29 % |
| `report_gs4u1.json` | refused | failed | 08:00:55.499 | the intent started a fresh open at 08:00:55.459, refused (`CAMERA_DISABLED … cannot open camera from background`); report 40 ms later |
| `report_gs4u2.json` | refused | failed | 08:00:58.025 | a plain `calibrate` (no segments), the same path |
| `report_gs4u3.json` | refused | failed | 08:01:00.511 | as gs4u1 |
| `report_gs4r1.json` | after the reset | ok, accepted | 08:01:07.131 | the intent opened the camera again (connect 08:01:06.296, opened 08:01:06.822); H 108.11 mm, spread 0.29 % |

- **Every calibrate intent ended with a report**, the refused ones within 40 ms of their open being refused and well inside `ActionTimeouts.CAMERA_WAIT_MS` (30 s). The open camera was taken away at 08:00:52.987 (`camera 0 error 3`), as soon as the UID went idle.
- **Each intent arriving while the camera was unavailable started a fresh open** (`ActionTimeouts.retryOnIntent`): one CameraService connect per intent, at 55.459, 57.986 and 00.455. After the reset, the next intent's open succeeded with no other help.
- **The in-app result is unchanged by the rebase:** gs4r0 and gs4r1 give 108.10 and 108.11 mm, against 108.02–108.08 mm in the earlier dry runs on the same bench, with the same drag ends and segment lengths (370, 429, 490 px).
- No app crash or ANR in the log.

**Changed for #52:** the segments path waits up to 5 s for the live preview to settle at the requested focus before it evaluates the drags. A camera error in that window ends the run (`failRun`). The wait's continuation now checks `isRunning(runId)`, as #52's photo and focus-search callbacks do, so a late continuation cannot finish a later run.

**Not exercised:** a camera lost during that 5 s wait (the refusal here always came before the run started), and the 30 s timer firing.

`logcat.txt` holds the `holoscope` and `CameraService` lines of the window.
