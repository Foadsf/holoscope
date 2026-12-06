# Predictions for the issue #104 fix on the test phone (a regression check of the paths it touches), written before any phone reading

The bugs in #104 need a missing stream configuration map, a photo that times out and is retried, or failed RAW captures, none of which this phone can be made to produce. So the hold checks that the changed paths still work on the fix build: photo delivery (the stale-image check), the RAW burst matcher (orphaned images closed), and the control restore after `record`. Sequence, fix build only, from a force-stopped app, all by intent:

1. `photo` twice: both `ok`. The stale-image rule does not reject this phone's own images, so image and result timestamps agree.
2. `raw_burst`, 8 frames: `ok`, with all 8 frames, and restarts no higher than earlier runs (0 to a few).
3. `record` with `--es tonemap linear --ei frames 30`: `ok`. Then `photo`: `ok`, so the restored controls (`applyControls` after the run) leave a camera that shoots.

Any `failed` status is reported as measured.
