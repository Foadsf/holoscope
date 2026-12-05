# HDR in a lit scene: result (2026-12-05)

`PREDICTION.md` was committed before the run: the question, the lit criterion, the light-source rule and the expected outcome.

**Light source:** the probe measured 0.29, against the rule's threshold of 11, so the desk light was still out. By the committed rule, the run turned on the app's light chip, the rear torch. The torch runs on constant current, so this run does not test flicker. `screen_probe.jpg` is the probe; `screen_torch_live.jpg` is the live view with the light on.

**The run** (`run/`, real UI with uiautomator taps only, APK built from 353f9b0, the light-chip fix):

1. Photo tab, then settings: light on, format HDR.
2. Shutter. Report `HDR_report_20261205-130333.json`, status ok, 3.76 s from shutter to saved.
3. The gallery opened `photo_20261205-130333_hdr.png`, captioned "Preview of merged_20261205-130333_g0.dng".
4. The light and the format were set back, and the script read back "Light, off" and "Save as Photo, on".

**The light-chip fix:** all three frames requested the torch and reported it on. Before 353f9b0, a RAW or HDR shot forced the torch off.

**Frames** (held auto exposure 20 ms at ISO 125; −4, −2, 0 EV):

| EV | Exposure | Mean above black (avg of 4 CFA) | Clipped |
|---|---|---|---|
| −4 | 1.25 ms | 8.6 DN | 0 |
| −2 | 5 ms | 35.1 DN | 0.0007 % |
| 0 | 20 ms | 141.9 DN | 1.2 % |

**Lit criterion:** the 0 EV frame's mean is 141.9 DN, so the scene is lit (the criterion is ≥ 20 DN).

**The merge:** ran on the CPU and rejected 0.34 %. Its clip level is 16 × white, so the preview's compression is 16.

**Result against the prediction:**

- **The planned check passes** (`run/libraw_check_hdr.json`, same script and criteria as run3):
  - sizes equal;
  - R/G +5.6 % and B/G −5.1 % (limit 10 %);
  - luminance correlation 0.985 on all pixels (limit 0.95);
  - so the HDR check that failed in the dark scene passes in a lit one, as predicted. This supports the view that the run3 failure came from the check's 8-bit output of a dark scene and not from the renderer. The run3 FAIL stays recorded.
- **The 16-bit diagnostic misses its stated 5 %** (`run/libraw_diag16_hdr.txt`): R/G differs by 5.8 % and B/G by 5.1 %; Pearson 0.985, Spearman 1.000. LibRaw at 8 and 16 bits now agree with each other (R/G 1.2062 against 1.2039), so quantisation no longer plays a part here.
  - The remaining ~5 % lies between the two renderers. The app uses the capture result's COLOR_CORRECTION_GAINS and TRANSFORM; LibRaw uses the DNG's AsShotNeutral and ColorMatrix.
  - The app's highlight compression may add to it: it scales each pixel, which re-weights the frame means.
  - Both causes are untested. The RAW previews, which have no compression, agreed with LibRaw within 1.2 %.
- **Focus:** AF had found nothing in the dark before the light came on (focus 0.03 D), so the image is out of focus. That does not affect the colour check.

**Phone procedure:**

- **Lock:** held from 13:02:21 to 13:04:54.
- **Battery:** 36.9 °C at the start and 37.6 °C at the end.
- **Rotation:** 1/0 before and after.
- **Gravity:** references at the start and end.
- **Display APK:** reinstalled at release.

**Still open:** an HDR run in ambient (mains) light, and flicker in the short HDR frames under 50 Hz. No mains light was on the desk at 13:02.
