# RAW and HDR from the Photo shutter (2026-12-05)

**What was run:** the app's real UI on the phone (SM-N950F, rear camera 0), driven with uiautomator taps only, with nothing set by intent:

1. Tap the Photo tab, open the settings, choose RAW, close the settings, then tap the shutter.
2. Open the Gallery and tap the new thumbnail.
3. Repeat steps 1 and 2 with HDR.
4. Set the format back to Photo.

The evidence run is `run3/`. Its APK was built from capture/photo-raw-hdr at 0aba72a.

## run3: both formats, one lock hold

| | RAW | HDR |
|---|---|---|
| Report | `RAW_report_20261205-125255.json`, status ok | `HDR_report_20261205-125355.json`, status ok |
| Frames | 8 × 20 ms, ISO 80 (held auto exposure) | −4, −2, 0 EV: 1.25, 5 and 20 ms, ISO 80, each applied as requested |
| Merge | Vulkan, 8 frames, ref 0, 0.001 % rejected | CPU, 3 frames, ref 2 (0 EV), clip level 16368 (16 × white) |
| Shutter to saved | 4.06 s (merge 2.73 s) | 3.44 s (merge 2.71 s) |
| Result | `merged_20261205-125255_g0.dng`, not in the repo (24 MB) | `merged_20261205-125355_g0.dng`, not in the repo (24 MB) |
| Gallery | `photo_…_raw.png`, 2016×1512, opened, captioned "Preview of merged_…_g0.dng" | `photo_…_hdr.png`, opened, captioned "Preview of merged_…_g0.dng" |

**Progress:** `screen_RAW_progress1.jpg` shows "RAW: merging 8 frames…" and `screen_HDR_progress1.jpg` shows "HDR: merging 3 frames…", with the shutter ring busy in both.

**Settings:** `screen_*_sheet.jpg` show the format row (Photo / RAW / HDR) in Photo mode's settings. The script checked that the chosen chip read back "Save as RAW, on" and "Save as HDR, on", and at the end "Save as Photo, on".

**The scene was dark:** the light on the desk went out between run2 (12:49) and run3 (12:52). Run3's frames average 2.1 DN above black (run2's were 24–39), and autofocus found nothing (0.03 D). The gravity readings at start and end match run2's tilt (37.5°), so the phone did not move. Run3 therefore shows that both formats work end to end, but not what the results look like in a lit scene. The RAW preview in light is in run2.

**Preview vs LibRaw (`libraw_check_plan.md`, written before any result was read):** `libraw_check.py` renders each merged DNG with LibRaw (rawpy) and compares it with the app's preview.

- **RAW, run3 (`libraw_check_raw.json`):** passes. Grey balance is within 1.2 % (R/G) and 0.8 % (B/G); luminance correlation is 0.9988.
- **HDR, run3 (`libraw_check_hdr.json`):** fails. B/G differs by 12.3 % (limit 10 %) and the correlation is 0.929 (limit 0.95).
  - **Likely cause:** the HDR DNG's white level is 16 × the reference's, so LibRaw's 8-bit output of this dark scene is 37 × darker than the app's and sits at 0–2 code values.
  - **Post-hoc diagnostic** (not the planned check; `libraw_diag16.py`, `libraw_diag16_hdr.txt`): with 16-bit linear LibRaw output, the balance differs by 2.1 % (R/G) and 3.2 % (B/G), with Pearson 0.996 and Spearman 0.990. This supports quantisation in the check, not a renderer error, but it does not replace the planned check.
  - **Still to measure:** an HDR run in a lit scene, with the planned check.

**Phone procedure:**

- **Lock:** held as hs-capture from 12:52:18 to 12:54:55.
- **Battery:** 36.5 °C at the start and at the end.
- **Rotation:** 1/0 before and after.
- **Gravity:** references at the start and end.
- **Display APK:** reinstalled at release.

## run2-hdr-plus2-failed: the first full run (code before 0aba72a)

**RAW worked in the lit scene:**

- **Report:** `RAW_report_20261205-124803.json`, status ok. It took 15 s, the merge ran on Vulkan, and the preview opened in the gallery.
- **Preview:** `raw_preview_half.jpg`.
- **LibRaw check:** passes (`libraw_check_raw.json`). Grey balance is within 0.3 % and 0.7 %, and the correlation is 0.9998.

**HDR failed** (`HDR_report_20261205-124911.json`). The bracket was then −2/0/+2 EV around 20 ms. The camera gave 33.3 ms for the +2 EV frame's 80 ms in the burst (frame duration 33.3 ms), and after 3 restarts the burst gave up: "frame 2 settings not applied". The fix in 0aba72a brackets down from the held exposure (−4/−2/0 EV), so no frame is longer than the live view's. Making long frames work in a burst would be a capture-engine change of its own.

**Also fixed in 0aba72a:** the progress line was hidden by the Photo hint. Switching RAW mode on reconfigures the camera, which reapplied the mode hint. The hint now waits while a run is busy, and Photo's hint describes RAW and HDR when they are chosen.

**Run 1 (not kept)** stopped before the shutter. My script looked for the settings button by its closed-state description, and the button reads "Hide camera settings" while the sheet is open.

## Limits

- No gate applies, and none is claimed.
- The HDR result in a lit scene is unmeasured.
- The previews are half resolution (one pixel per 2×2 Bayer quad). They are for viewing; the DNG is the result.
- HDR exposures shorter than 10 ms under 50 Hz light can carry flicker. The merge's rejection handles it per tile; it was not measured here.
