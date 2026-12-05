# HDR in a lit scene: prediction (written 2026-12-05, before any reading of this run)

**Question:** the planned LibRaw check of run3's HDR preview failed (B/G 12.3 %, luminance correlation 0.929) in a scene that had gone dark. The hypothesis is that the check, not the renderer, fails: LibRaw's 8-bit output of a scene 16 × below the DNG's white level sits at 0–2 code values. If so, the same check passes in a lit scene. If the renderer is wrong, it fails there too.

**The run:**

- **App:** the real UI with uiautomator taps only. Photo tab, then settings, then HDR, then the shutter, then the gallery opens the preview.
- **Code:** capture/photo-raw-hdr with this commit. Its only change from 0aba72a is that a RAW/HDR shot keeps the light chip's state, where it used to force the light off.
- **Exposure:** auto, held at the shutter. Focus is AF.

**What counts as lit, fixed now:** the 0 EV frame's mean above black, averaged over the four CFA channels, is at least 20 DN (run2's lit RAW frames had 24–39 DN). Below that, the run is reported as not lit and the question stays open.

**Light source, decided now:**

1. **Ambient:** if a short probe (a screencap of the live view under the lock) shows the desk lit as in run2, the run uses ambient light with the light chip off.
2. **The phone's own light:** otherwise the run turns on the app's light chip (the rear torch, constant current, no flicker) and is labelled torch-lit. A torch-lit pass settles the colour question for a lit scene. An ambient-lit run is still wanted, both for the flicker question and as the scene a user would shoot.

**Prediction:** the check runs unchanged (`../2026-12-05-shutter/libraw_check.py --hdr`, criteria in `../2026-12-05-shutter/libraw_check_plan.md`).

- Sizes are equal.
- Frame-mean R/G and B/G (linear) agree within 10 %.
- Luminance correlation is at least 0.95 on the pixels LibRaw does not clip.

The 16-bit diagnostic (`libraw_diag16.py`) is run as well and is expected to agree within 5 %.

**If the check fails in a lit scene,** that is reported as a renderer FAIL with its numbers. Neither the check nor the renderer is changed to pass it.

**Probe rule, fixed before the probe:** a screencap of the live view in Photo mode, 4 s after the app comes to the front. Its mean grey level over rows 300–2200 and columns 100–1340 of the 1440×2960 screen decides the light source. On the earlier screens, the lit runs (run2, Stack run 2) measured 21.8 and the dark run3 measured 2.9. Ambient light is used if the probe reaches 11 or more (half of lit); below that the run uses the light chip.