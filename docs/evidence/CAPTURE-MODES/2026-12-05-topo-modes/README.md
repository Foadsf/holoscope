# focus_stack and imu_burst on the test phone, 2026-12-05

Functional runs of the two topography capture modes (no gate) on the SM-N950F, rear camera 0, app built from `capture/topo-modes` at 9ab906d. Commands are in `command.txt`, times and temperatures in `run_log.txt`; the battery was at 29.0 °C. The bench was in its temporary position (moved at about 01:28).

**Geometry references.** A gravity record (`record`, 5 frames with the IMU) was taken at the start and end of the hold. Screencaps were also taken but are not committed, because they show the screen.
- Gravity moved 0.034° between start and end; the tilt was 16.05°.
- The scene correlated at only 0.65, because the two references were at different focus: 0.03 D at the start (the app had just restarted) and 10 D at the end (where the stack leaves the lens). Low-passed, the frames correlate at 0.974 with zero shift.
- So the geometry did not change. Later references are compared at the same focus or low-passed.

**`focus_stack` (`tstack1`, defaults: 16 slices from 0 to 10 D, one frame each, IMU on).**
- 16 of 16 slices settled. Each reported focus matches its request within 0.03 D (0.03 against 0.00 D at the infinity end, 0.00 elsewhere), and the lens was stationary on every slice.
- Settle times: median 324 ms, at most 336 ms (the limit is 1.5 s).
- 16 frames and 8387 IMU events were recorded.

**`imu_burst` (`tburst1`, defaults: 90 frames, `max_exposure_us` 10000).**
- 90 frames at 10 ms and ISO 80. The held exposure was already 10 ms, so the cap was met but not exercised beyond that.
- OIS was off on every frame (no OIS flag), and 5250 IMU events were recorded.
