import sys
import cv2, numpy as np
d = sys.argv[1]
t = cv2.imread(d + r"\tsr3_af_f0.png", cv2.IMREAD_GRAYSCALE).astype(np.float32)
w = cv2.cvtColor(cv2.imread(d + r"\photo_wid_85.png"), cv2.COLOR_BGR2GRAY).astype(np.float32)
# camera-2 frame vs the wide photo: for each scale s (camera-2 px per wide px), blur the resized wide and find the best
# normalised cross-correlation of the camera-2 frame (downsampled 4x) inside it
tt = cv2.resize(t, (360, 270), interpolation=cv2.INTER_AREA)
best = []
for s in np.arange(0.20, 0.95, 0.01):
    ws = cv2.resize(w, (int(4032 * s / 4), int(3024 * s / 4)), interpolation=cv2.INTER_AREA)
    if ws.shape[0] < tt.shape[0] or ws.shape[1] < tt.shape[1]:
        continue
    for sig in (0, 2, 4, 6):
        wb = cv2.GaussianBlur(ws, (0, 0), sig) if sig else ws
        r = cv2.matchTemplate(wb, tt, cv2.TM_CCOEFF_NORMED)
        _, mx, _, loc = cv2.minMaxLoc(r)
        best.append((mx, round(float(s), 2), sig, loc))
best.sort(reverse=True)
for b in best[:6]:
    print("ncc %.3f scale %.2f blur_sigma(px@1/4) %d loc %s" % b)
