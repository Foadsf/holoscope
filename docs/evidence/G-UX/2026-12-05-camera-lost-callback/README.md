# CameraController reports a taken camera, functional run (not a gate verdict)

Six runs on 2026-12-05, each installed with `adb install -r`. Each run started the app, then started the phone's camera app (`org.lineageos.aperture/.CameraActivity`) over it and brought the app back, three times, 4 s apart. Rotation was 1/0 before and after every run, and the display APK was reinstalled. Commands: `command.txt`.

| Run | Build | Battery °C | Gravity moved |
|---|---|---|---|
| `run1/` 07:34 | first build on #52's head: no status clear in `onOpened` | 24.0 → 24.4 | 0.204° |
| `run2/` 07:38 | #52's head, status clear added | 27.2 → 27.5 | 0.071° |
| `run3-debug/` 07:43 | run 2's build plus three temporary log lines (`DBG`, not committed) printing the open's generation in the disconnect callback and in `close()` | 29.4 → 29.6 | 0.026° |
| `run4-rebased/` 08:16 | rebased on main 44e0aae; the lost flag was still cleared when an open was attempted | 35.2 → 35.1 | 0.049° |
| `run5/` 08:19 | the lost flag is cleared at `onOpened`, with no second open while one is in flight; a camera error after the device opened still counted as a loss | 33.9 → 33.6 | 0.165° |
| `run6-final/` 08:31 | this PR's head: a camera error is retried or falls back as before #56, whether or not the device had opened; only a disconnect is a loss | 37.2 → 37.3 | 0.060° |

The callback does not depend on the geometry, so the gravity changes do not affect the result.

| Run, cycle | Camera service | App (`logcat_main.txt`) | App stopped (`logcat_events.txt`) | Back in the app |
|---|---|---|---|---|
| 1, 2 | camera app connects 07:34:52.701, evicts; app's client disconnected 53.315 | `camera 0 disconnected; camera lost` 53.328 | 53.325 | `opened camera 0` 58.241 |
| 1, 3 | connects 07:35:01.500, evicts; disconnected 02.070 | `camera lost` 02.074 | 01.832 | `opened camera 0` 06.766 |
| 2, 2 | connects 07:39:08.607, evicts; disconnected 09.325 | `camera lost` 09.337 | 09.260 | `opened camera 0` 14.254 |
| 2, 3 | connects 07:39:21.420, evicts; disconnected 22.069 | `camera lost` 22.074 | 21.615 | `opened camera 0` 26.676 |
| 3, 2 | evicts 07:43:35.129; disconnected 35.793 | `DBG disconnected g 4 gen 4` 35.797, `close posted gen 4` 35.798, `camera lost` 35.813, `close runs gen 5` 35.814 | 35.822 | `opened camera 0` 40.823 |
| 3, 3 | evicts 07:43:47.578; disconnected 48.228 | `DBG disconnected g 7 gen 7` 47.580, `close posted gen 7` 48.213, `camera lost` 48.229, `close runs gen 8` 48.230 | 48.245 | `opened camera 0` 53.127 |
| 4, 1 | "evicted due to device status change from HAL" 08:17:11.942; app disconnected 11.951; the camera app's connect is rejected ("camera 0 is not connected") | `camera lost` 11.972; at `onStart` 12.157, `no camera` 12.159 | 11.465 | not reopened at this return (pause and resume only) |
| 4, 2 | camera app connects 08:17:22.910, nothing to evict | none | 23.529 | `opened camera 0` 28.133 (`onStart`) |
| 4, 3 | evicts 08:17:35.378; disconnected 36.048 | `camera lost` 36.072 | 35.564 | `opened camera 0` 40.558 |
| 5, 2 | evicts 08:19:59.348; disconnected 59.932 | `camera lost` 59.948 | 59.511 | one connect 08:20:03.297, `opened camera 0` 04.498 |
| 5, 3 | evicts 08:20:11.280; disconnected 11.884 | `camera lost` 11.885 | 11.803 | one connect 08:20:15.642, `opened camera 0` 16.760 |
| 6, 2 | evicts 08:32:03.726; disconnected 04.395 | `camera lost` 04.397 | 04.440 | one connect 08:32:08.256, `opened camera 0` 09.361 |
| 6, 3 | evicts 08:32:16.126; disconnected 16.733 | `camera lost` 16.743 | 16.731 | one connect 08:32:20.609, `opened camera 0` 21.701 |

- **Every loss in the logs was reported once.** That is eleven evictions of the app's client plus the HAL status change in run 4, all delivered as `onDisconnected`. Each produced one `onLost`, within 25 ms of the camera service's disconnect line. There were no `onLost` calls without a loss.
- **Some cycles are missing from the main log.** The main ring buffer is 256 KiB, and the app's orientation lines filled it, so cycle 1 of runs 1, 2, 3, 5 and 6 is not in the main log. The event log still has those cycles' lifecycle. The screen checks of runs 2 to 6 cover them: no lost status was on screen after any return.
- **The disconnect callback starts before the app's own close (run 3).** The callback begins on the camera thread as soon as the camera service starts the eviction, while the open is still current (`g` equals `gen`). It then waits inside camera2 (`Long monitor contention ... stopRepeating`/`close`) until the service finishes, 15 to 650 ms. `onStop` posts the app's `close()` during that wait, and the close runs after the callback, one generation later. A disconnect that arrives after the app's close is ignored, because the generation has moved on. The service's "Disconnected client" line and `wm_on_stop_called` are written when those steps end, which is why runs 1 and 2 seemed to show the disconnect after `onStop`.
- **A failed reopen (run 4, cycle 1).** In run 4, cycle 1, the HAL briefly took camera 0 offline. The loss was reported, but the reopen at `onStart` found no camera. That build cleared the lost flag when the open was attempted, so the next resume did not try again. The app recovered only at the next `onStart`, in cycle 2. Run 5's build clears the flag at `onOpened` instead, so a failed reopen is tried again at the next resume or top-focus gain. It also skips that resume reopen while `onStart`'s open is still in flight. Runs 5 and 6 show one camera connect per return. The HAL event did not recur in runs 5 and 6, so the retry after a failed reopen is UNMEASURED on the phone.
- **The reopen went through `onStart` in every cycle.** On this phone the camera app stops the app, so `startLive` reopens the camera. The reopen at resume or at regained top focus (`reopenAfterLoss`) did not run, and neither did #52's 1 s check. They are for the case where the camera is taken while the app stays paused but visible (split screen). That case cannot be entered from the shell on this phone without changing a system setting (see `../2026-12-05-camera-stays-open-g17/README.md`). That path is UNMEASURED on the phone.
- **A camera error is not a loss (run 6's build).** No loss on the phone came through `onError`. Runs 1 to 5 also counted an in-use or disabled error after the device opened as a loss. On the API 21 emulator, CI run 47493707706 attempt 1, the camera service died under every open, and the legacy shim reported each death as error 1 (in use). The app then waited for the next resume, reopened, saw the service die again, and four camera actions in a row ran out their 30 s camera wait. Run 6's build handles every error as before #56: in use is retried at once, then the next lens is tried.

The screen check (runs 2 to 6) reads a `uiautomator` dump 4 s after each return. Every dump held the app's nodes, so the check could see the app's text. There was no positive control: the lost status is never on screen while the camera app is in front.
