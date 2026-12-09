# Released APK: black live view on a fresh install (2026-12-09)

Phone: SM-N950F (LineageOS, API 33), the test phone. Build under test before the fix: `holoscope-release.apk` from the `continuous` release (a974c95), installed fresh (the CI signs with an ephemeral key, so an earlier build had to be removed first, which also removed the stored camera facts).

## Before (a974c95, fresh install)

The live view stays black ([before-continuous-a974c95.jpg](before-continuous-a974c95.jpg)). Logcat:

```
W/CameraDevice-JV-2: Stream configuration failed due to: endConfigure:659: Camera 2: Unsupported set of inputs/outputs provided   (x3)
I/holoscope: opened camera 2 preview 1920x1440 photo 4032x3024 (jpeg) config 3 notes [camera 2: stream set 0 refused, camera 2: stream set 1 refused, camera 2: stream set 2 refused, camera 2: single YUV stream 1440x1080]
```

Camera 2 is the bridged camera; its characteristics claim a tele sensor, so with no measured table and no stored failure it ranks first. It refuses every set with a preview and accepts stream set 3 (one YUV stream, no preview). Its results verify, so the controller keeps it, and nothing draws that stream on the screen. On the bench phone used before, camera 2 had been tried last only because an earlier run had stored `failed_2` ("no stream configuration accepted"), see `2026-12-05-topo-modes/report_*.json`; a fresh install has no such entry.

Separating check on the same install: `am start -n io.github.foadsf.holoscope/.MainActivity --es camera 0` showed the live view at once.

## After (this change, release build, fresh install, no extras)

```
W/holoscope.cam: camera 2: no live preview (accepts only a single YUV stream)
I/holoscope: opened camera 0 preview 1440x1080 photo 4032x3024 (yuv) config 0 notes [camera 2: stream set 0 refused, camera 2: stream set 1 refused, camera 2: stream set 2 refused, camera 2: no live preview (accepts only a single YUV stream)]
```

The live view shows the scene ([after-fix-fresh-install.jpg](after-fix-fresh-install.jpg)); on the next open camera 2 is tried last (`camera 2 tried last: failed before (camera 2: no live preview ...)`). Tap-through from the shutter on the same install, reports in this folder: Photo `raw_burst` ok (073027), Stack ok (073150), Super-res ok (073218), Stitch cancelled by the mode switch while waiting for motion (073247), Measure shows its overlay (no capture), Surface ok (073352). A camera asked for by id (`--es camera 2`) still gets the single stream.
