# Cross-check of the app's RAW/HDR preview against LibRaw (written 2026-12-05 before reading the run)

Not a gate. This is a consistency check of the preview renderer against an independent DNG reader.

**Method:** rawpy (LibRaw 0.28) opens each merged DNG with `use_camera_wb=True`, `half_size=True`, `output_color=sRGB`, `gamma=(2.4, 12.92)`, `no_auto_bright=True` and `output_bps=8`. The result is compared with the app's preview PNG at the same half resolution, both in the sensor frame.

**Expected:**

1. The sizes are equal: half of the raw size.
2. Grey balance: the frame-mean R/G and B/G of each image, in linear light, agree within 10 %. This checks the white balance and the colour matrix together.
3. Structure: with each image's luminance scaled to the same mean, the Pearson correlation is at least 0.95. For RAW this is on the whole frame. For HDR it is on pixels that LibRaw does not clip, because LibRaw clips at the DNG white level and the app compresses up to it instead.
4. Brightness: no check. LibRaw maps white with its own scaling, and the app does not.

**If a check fails,** it is reported as a failure with its numbers. The renderer is not tuned to make it pass.
