# Blur measurement and held-out check: the procedure (written 2026-12-06, before any reading on this bench)

**Calibration capture** (one lock hold, the display build at main 1d832fb, the real UI with uiautomator taps):

1. Photo tab, format RAW, then the shutter.
2. The shot finds its own focus (#76), then takes the RAW burst and saves the merged DNG.
3. The format is set back to Photo.

**Finding the edges** (`python/holoscope/sharpen.py`; nothing positional is carried over or typed in):

- **The square:** the card's dark square is the largest dark component on an 8× reduced luminance. It is about square (aspect 0.7–1.4), fills ≥ 85 % of its box, does not touch the frame, and sits on a ring that is ≥ 80 % bright. The thresholds are fractions of the image's own 90th-percentile level.
- **The edge strips:** each strip is the middle 60 % of one side of the square, ±40 px across the edge.
- **The PSF edge:** the left edge. Its slanted-edge ESF (¼-px bins) is fitted with a Gaussian edge, which gives σ in full-resolution pixels at the shot's focus distance.
- **The held-out edge:** the top edge. It is never used to fit anything and only judges MTF50 and overshoot.
- **Validity:** a slanted-edge result is valid only if the fitted edge sweeps ≥ 1 px of phase over the strip's rows.

**The image measured:** the merged DNG. The black level is removed, the image is scaled to white, white-balanced with AsShotNeutral and demosaicked with Malvar–He–Cutler, as the app's sharpened photo is. Luminance is 0.2126 R + 0.7152 G + 0.0722 B. App photos (PNG) are measured after decoding sRGB to linear.
