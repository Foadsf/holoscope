# G-TOPO-LED-1 on the phone, 2026-12-04: FAIL (capture saturated)

Phone: SM-N950F camera 0, static on its stand, rear torch. One unlit and one lit photo through the app's `photo` intent, focus 8.70 D (both reported 8.70 D), exposure 10 ms (one 100 Hz mains flicker cycle), ISO 100, both frames reported with the requested torch state.

Result: **fail.** Metal cells labelled glossy 23 of 73 (31.5 %), paper cells labelled diffuse 0 of 48 (0 %); the gate needs 95 % in each class. The card's own cells (card_unscored, 19) were all labelled glossy; they are not scored.

Why it failed: the capture, not a verdict on the method. 41 % of the lit frame is at 250–255. Every paper and blade region of the mask is fully saturated in the lit frame; the gloss map treats a saturated cell as specular, so all of them read as glossy:

| Region (mask) | unlit median | lit median | lit saturated | median (lit − unlit)/unlit |
|---|---|---|---|---|
| blade, below the holes | 52 | 255 | 100 % | 3.90 (clipped) |
| blade, right of the text | 30 | 255 | 100 % | 7.50 (clipped) |
| ruler, left | 101 | 131 | 0 % | 0.29 |
| ruler, right | 41 | 96 | 0 % | 1.32 |
| paper, three regions | 111–122 | 255 | 100 % | 1.09–1.30 (clipped) |
| card (unscored), two regions | 103–108 | 253–255 | 81–100 % | 1.36–1.45 |

The exposure was set for room light, and the torch at about 100 mm adds several times that on white paper. Also, the photo PNGs are tone-mapped, not linear, so (lit − unlit)/unlit on them is biased even without clipping.

What a valid run needs (the gate is unchanged): linear frames (RAW, e.g. hs-capture's `raw_burst` or `led_interleave`), still 10 ms (a whole flicker cycle) with the ISO lowered and/or the torch current reduced until no masked cell has more than 1 % of its pixels saturated in the lit frame, checked before scoring.

Truth: `mask.json`, drawn on this pair's unlit frame before the lit frame was opened (commit 5b4add2). An older mask, drawn on a photo taken before the bench was rearranged, is kept under `superseded/` and was never scored. Files: `result.json`, `gloss_overlay.jpg` (glossy cells tinted red; mask outlines: yellow metal, blue paper, magenta card), `gloss_index.npy`, `pair.json` (the capture reports), `command.txt`.
