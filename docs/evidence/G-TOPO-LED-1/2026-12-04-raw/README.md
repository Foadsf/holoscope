# G-TOPO-LED-1, RAW rerun, phone, 2026-12-04: FAIL

**Verdict: fail.** Diffuse cells are 100 % right (48 of 48), but metal cells only 34 % (25 of 73), against 95 % for each class. The blade, which lies in the torch's specular cone, is detected. The steel ruler, which is outside that cone, is not.

## Capture

Phone: SM-N950F camera 0, static on the stand, with the bench unchanged since the first run. App: capture/lights e94ec75, installed under the phone lock at 18:30:08 (base.apk sha256 332898711216abbffa782a24bcb298fd132962ad3b85faa3b534fe1b146ff25d, `app.txt`). Two `raw_burst` runs, `report_tled2-unlit.json` then `report_tled2-lit.json`:

- 8 RAW16 frames each, 10-bit, white level 1023, black 0 (the camera's static black; dark mean under 1 DN);
- 10 ms, ISO 64 (the minimum), focus 8.7 D, align and merge off;
- torch off, then on; every lit frame reports the torch on.

Inter-frame shake is at most 0.31 px. After the run the display APK was reinstalled and rotation set to portrait (accelerometer 1, user_rotation 0).

## Truth, fixed before any lit frame was opened

The first run's polygons were re-checked on the 8-frame unlit RAW mean (`mask_on_unlit.jpg`) and committed in 23b5a82 before scoring. Every polygon lies on its material:

- metal: the blade (2 boxes) and the steel ruler (2 boxes);
- diffuse: the white paper strip (3 boxes);
- the card: reported, not scored.

The RAW input parameters were fixed in the same commit: a 2 × 2 CFA mean in DN, saturation guard at 1015 DN, minimum unlit level 8 DN. Cells are 64 px and the classifier is unchanged.

## Result (`result.json`, `gloss_overlay.jpg`, `gloss_index.npy`)

| Polygon | Cells | Called glossy | q = (lit − unlit) / unlit, median | Unlit (DN) | Lit (DN) | Saturated |
|---|---|---|---|---|---|---|
| Blade, right of the logo | 8 | 0.88 | 31 | 31 | 1001 | 44 % |
| Blade, left of the text | 8 | 1.00 | 57 | 18 | 1023 | 100 % |
| Ruler, upper box | 28 | 0.36 | 0.25 | 69 | 87 | 0 |
| Ruler, lower box | 29 | 0.00 | 1.25 | 25 | 57 | 0 |
| Paper, 3 boxes | 48 | 0.00 | 9.0–10.1 | 80–91 | 836–912 | 0 |

Saturation no longer decides the outcome: 4.2 % of lit pixels are saturated after 2 × 2 binning, and 11 % of raw pixels per frame clip. All of that is on the blade and the bright paper, and the blade cells are still called glossy.

## What the data show

The ruler gains almost nothing from the torch (q 0.25–1.25, against about 9–10 on paper). Under room light alone it is already as bright as paper or brighter, because it mirrors the room. A flat metal surface outside the source's specular cone returns little of the source. So the index, which looks for a highlight above the diffuse trend, has nothing to find there. Off-specular metal reads as anomalously low q rather than high q.

The following is a hypothesis for a new method; it was not tested on this run, and testing it on this run would be tuning on the evaluation data: a two-sided test that flags cells far below the paper's q trend as specular. Any such method needs a fresh run, scored once, with its parameters fixed first.

`command.txt` lists the commands.
