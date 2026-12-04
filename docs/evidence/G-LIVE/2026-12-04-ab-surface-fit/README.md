# A/B: GL surface fitted to the camera image

Supporting evidence for the renderer change in 925960b, recorded on the same phone with a working-tree build one commit-equivalent earlier (it lacked only the camera-unavailable report path, which these runs never reach). Not gate results: the gate runs are in `../2026-12-04-cam0-1440x1080-ae-peaking/`.

| run | surface | exposure | displayed fps | interval p95 | latency median / p95 (swap) | GPU per frame |
|---|---|---|---|---|---|---|
| glive-full1 | 1440 x 2816 (full view) | auto, 20 ms | 29.98 | 43.9 ms | 105.9 / 115.5 ms | 14.1 ms |
| glive-fit2 | 1080 x 2112 (fitted) | auto, 20 ms | 30.08 | 36.3 ms | 99.9 / 108.9 ms | 8.9 ms |
| glive-exp8b | 1080 x 2112 (fitted) | manual 8 ms, ISO 400 | 30.07 | 36.1 ms | 87.9 / 97.3 ms | — |

The camera delivers each frame to the app about 92 ms after its sensor timestamp at a 20 ms exposure (82 ms at 8 ms): exposure, 32 ms rolling-shutter readout, then the ISP and buffer queue. That alone exceeds G-LIVE-2's 70 ms median, so the renderer cannot make G-LIVE-2 pass on this phone.
