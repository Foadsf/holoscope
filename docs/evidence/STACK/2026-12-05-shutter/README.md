# Stack mode from the shutter, one phone run (2026-12-05)

**What was run:** the app's real UI on the phone (SM-N950F, rear camera 0), driven with uiautomator taps only. The script tapped the Stack tab, then the shutter, then Gallery, then the new thumbnail. No intent set any Stack parameter. The APK was built from capture/stack-mode at 2b3e8d1, which is 6fb3b8f plus this branch's three commits. The pushed branch is the same work rebased onto 6f7c26b, which brings only hs-topo's Surface formatting and accessibility changes.

**Settings:** the defaults, 10 slices over a 2 D range (±1 D) centred on the current focus. Autofocus was on and had put the lens at 3.52 D (`stack_centre_d` 3.517), so the slices ran from 2.52 to 4.52 D. That is about 22–40 cm, which brackets the tilted desk scene.

**Result (`report_20261205-122317.json`):** status `ok`, no warnings.

- **Slices:** all 10 reported settled within 0.05 D, and each capture result's LENS_FOCUS_DISTANCE equals the requested focus.
- **Exposure:** held from the live view at 20 ms and ISO 80, with OIS off.
- **Timing:** 11.7 s to capture, 0.53 s of merge after the last photo, then the PNG save. Shutter to saved was 13.1 s.
- **Output:** a 4032×3024 colour all-in-focus image from core topo_dff (`DepthFromFocus.addSliceNv21`; chroma comes from the slice each 2×2 block chose). Breathing was corrected with the thin-lens scale, 0.9952 to 1.0039 about the middle slice. The middle slice's capture result is the reference.
- **Saved as:** `photo_20261205-122317.png`, the same PNG and capture .mcap as a Photo.

**Screens:**

- `screen_stack_mode.jpg`: the live view in Stack mode before the shutter.
- `screen_progress.jpg`: during capture, with the status line "Stack: photo 3 of 10" and the lens at 2.96 D.
- `screen_gallery.jpg`: the gallery listing, with the new result first.
- `screen_gallery_open.jpg`: the result opened in the gallery, captioned with its file name. The script checked the opened file name against the report's PNG and found it matched.

**Result crops:** `aif_quarter.jpg` is the whole result at ¼ size. The three 1:1 crops are from the full-resolution PNG.

- **Near:** the ruler figures and mm ticks, at the bottom right of the stored frame.
- **Card:** the calibration card.
- **Far:** the spring grips, at the top left.

**Phone procedure:**

- **Lock:** held as hs-capture from 12:22:51 to 12:24:10, about 1.3 min.
- **Battery:** 33.9 °C at the start and 34.1 °C at the end (limit 40 °C).
- **Rotation:** accelerometer_rotation=1 and user_rotation=0, both before and after.
- **Gravity:** references at the start and end (`report_grav_*.json`).
- **Display APK:** reinstalled at release.

**Limits:**

- This run shows the feature working end to end. It is not a measurement of sharpness gain. The phone kept only the middle slice, so there is no single-slice image to compare against, and nothing here is a gate.
- `pixel_share` is close to 0.1 for every slice. Large dark or low-texture areas, such as the wood and the shadowed far side, choose their slice from noise; that is expected from the core's selection, as hs-topo found for Surface. The far crop shows some speckle in its dark areas.
- Only one scene, one camera and the default settings were run.

## run1-focus-off-scene (the run before, kept for the record)

The first run, at 12:19, also completed from the shutter to the gallery (status `ok`, 13.4 s). Its result is blurred everywhere, and the cause was in my script, not the app. The script's gravity-reference capture passed `focus_d 7.77`, a value left over from the bench procedure. The app kept that manual focus, so the stack covered 6.77–8.77 D, about 11–15 cm, and nothing in the scene is that close. The live view before the shutter (`screen_stack_mode.jpg`, 129 mm) was already blurred. After I removed the override, the app ran on autofocus and run 2 centred on the scene. This shows that Stack brackets the current focus as the user sees it in the live view.
