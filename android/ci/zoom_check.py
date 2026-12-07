#!/usr/bin/env python3
"""Issue #128: the gallery viewer keeps the picture on the view. On an unlocked emulator: push a test photo, open it
in the gallery viewer, then drive four multitouch gestures with raw ``sendevent`` (MT protocol B) and read the
viewer's state that it logs when a finger lifts (``gallery view event=... zoom=... image=l,t,r,b view=w,h``):

1. pinch out (vertical, centred): the zoom must exceed 1.5, or the gestures did not register (not measured);
2. pan right twice by 90 % of the width: no gap may open at the picture's left edge;
3. pinch back to 1x around a point off the centre: the picture must end centred;
4. pinch out, lift the first finger, move the other 5 px left: the picture must move 5 px, not jump.

    python3 android/ci/zoom_check.py OUT_DIR PKG

Exit 0 pass, 1 fail, 3 not measured. Stdlib only. Deletes the photo it pushed; changes nothing else.
"""
from __future__ import annotations

import json
import re
import struct
import subprocess
import sys
import time
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from insets_check import from_hierarchy  # noqa: E402

NAME = "photo_20261207-120000.png"  # a shutter photo's name, so the grid shows it with test captures hidden
LINE = re.compile(r"gallery view event=(\w+) zoom=([\d.]+) image=([-\d.]+),([-\d.]+),([-\d.]+),([-\d.]+) "
                  r"view=(\d+),(\d+)")


def adb(*args: str, check: bool = False, timeout: int = 60) -> str:
    r = subprocess.run(["adb", *args], capture_output=True, text=True, timeout=timeout)
    if check and r.returncode != 0:
        raise RuntimeError(f"adb {' '.join(args)}: {r.stderr or r.stdout}")
    return r.stdout


def png(path: Path, w: int = 1200, h: int = 900) -> None:
    """A grey ramp with a dark grid every 50 px: plain to decode, easy to see on a screenshot."""
    rows = []
    for y in range(h):
        row = bytearray([0])
        for x in range(w):
            v = 40 if (x % 50 == 0 or y % 50 == 0) else 80 + (150 * x) // w
            row += bytes((v, v, 255 - v))
        rows.append(bytes(row))
    raw = zlib.compress(b"".join(rows), 6)

    def chunk(t: bytes, d: bytes) -> bytes:
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)

    path.write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
                     + chunk(b"IDAT", raw) + chunk(b"IEND", b""))


def dump_nodes() -> list[tuple[str, str, tuple[int, int, int, int]]]:
    for _ in range(6):
        adb("shell", "rm -f /sdcard/hs_zoom.xml")
        adb("shell", "uiautomator dump /sdcard/hs_zoom.xml")
        xml = adb("exec-out", "cat /sdcard/hs_zoom.xml")
        if xml.startswith("<?xml"):
            adb("shell", "rm -f /sdcard/hs_zoom.xml")
            out = []
            for m in re.finditer(r'<node [^>]*?class="([^"]*)"[^>]*?content-desc="([^"]*)"[^>]*?'
                                 r'bounds="\[(\d+),(\d+)\]\[(\d+),(\d+)\]"', xml):
                out.append((m.group(1), m.group(2), tuple(int(m.group(k)) for k in range(3, 7))))
            return out
        time.sleep(1)
    return []


def hierarchy(out: Path, key: str, pkg: str) -> list[tuple[str, tuple[int, int, int, int]]]:
    """Clickable visible views of the app's top activity from ``dumpsys activity top``: on these images uiautomator
    cannot dump while the live camera screen is up (ui_main*.xml come out empty)."""
    top = adb("shell", "dumpsys activity top")
    (out / f"{key}_activity_top.txt").write_text(top, encoding="utf-8")
    return [(c, tuple(int(v) for v in b)) for c, b in from_hierarchy(top, pkg)]


def tap_centre(b: tuple[int, int, int, int]) -> None:
    adb("shell", f"input tap {(b[0] + b[2]) // 2} {(b[1] + b[3]) // 2}")


def touch_device() -> tuple[str, dict[int, tuple[int, int]]] | None:
    """The multitouch device and its absolute axes (code -> (min, max))."""
    txt = adb("shell", "getevent -p")
    dev, axes, found = None, {}, None
    for ln in txt.splitlines():
        m = re.match(r"add device \d+: (\S+)", ln)
        if m:
            if dev and 0x35 in axes and 0x36 in axes:
                found = (dev, axes)
                break
            dev, axes = m.group(1), {}
            continue
        m = re.search(r"\b([0-9a-f]{4})\s*:\s*value -?\d+, min (-?\d+), max (-?\d+)", ln)
        if m and dev:
            axes[int(m.group(1), 16)] = (int(m.group(2)), int(m.group(3)))
    if not found and dev and 0x35 in axes and 0x36 in axes:
        found = (dev, axes)
    return found


class Gesture:
    """A sendevent script: frames of MT protocol B slot updates, each ended by SYN_REPORT and a short sleep."""

    def __init__(self, dev: str, axes: dict[int, tuple[int, int]], w: int, h: int):
        self.dev, self.axes, self.w, self.h = dev, axes, w, h
        self.lines: list[str] = []
        self.down_slots: set[int] = set()
        self.tid = 100

    def _ev(self, t: int, c: int, v: int) -> None:
        self.lines.append(f"sendevent {self.dev} {t} {c} {v}")

    def _xy(self, slot: int, x: float, y: float) -> None:
        mx, my = self.axes[0x35][1], self.axes[0x36][1]
        self._ev(3, 0x2F, slot)
        self._ev(3, 0x35, round(x * (mx + 1) / self.w))
        self._ev(3, 0x36, round(y * (my + 1) / self.h))

    def frame(self, downs=(), moves=(), ups=()) -> None:
        for slot, x, y in downs:
            self._ev(3, 0x2F, slot)
            self.tid += 1
            self._ev(3, 0x39, self.tid)
            if 0x30 in self.axes:
                self._ev(3, 0x30, max(1, self.axes[0x30][1] // 8))
            if 0x3A in self.axes:
                self._ev(3, 0x3A, max(1, self.axes[0x3A][1] // 2))
            self._xy(slot, x, y)
            if not self.down_slots:
                self._ev(1, 0x14A, 1)
            self.down_slots.add(slot)
        for slot, x, y in moves:
            self._xy(slot, x, y)
        for slot in ups:
            self._ev(3, 0x2F, slot)
            self._ev(3, 0x39, -1)
            self.down_slots.discard(slot)
            if not self.down_slots:
                self._ev(1, 0x14A, 0)
        self._ev(0, 0, 0)
        self.lines.append("sleep 0.02")

    def two(self, a0, a1, b0, b1, steps: int = 12, lift_first_only: bool = False) -> None:
        """Fingers 0 and 1 from a0, b0 to a1, b1; then both lift, finger 0 first."""
        self.frame(downs=[(0, *a0), (1, *b0)])
        for k in range(1, steps + 1):
            t = k / steps
            self.frame(moves=[(0, a0[0] + t * (a1[0] - a0[0]), a0[1] + t * (a1[1] - a0[1])),
                              (1, b0[0] + t * (b1[0] - b0[0]), b0[1] + t * (b1[1] - b0[1]))])
        self.frame(ups=[0])
        if not lift_first_only:
            self.frame(ups=[1])

    def run(self, tag: str) -> None:
        local = Path(f"/tmp/hs_{tag}.sh") if Path("/tmp").is_dir() else Path(f"hs_{tag}.sh")
        local.write_text("\n".join(self.lines) + "\n", encoding="ascii")
        adb("push", str(local), f"/data/local/tmp/hs_{tag}.sh", check=True)
        adb("shell", f"sh /data/local/tmp/hs_{tag}.sh", timeout=120)
        adb("shell", f"rm -f /data/local/tmp/hs_{tag}.sh")
        self.lines = []
        time.sleep(1.0)


def states() -> list[dict]:
    out = []
    for ln in adb("logcat", "-d", "-s", "holoscope.ui:I").splitlines():
        m = LINE.search(ln)
        if m:
            g = m.groups()
            out.append({"event": g[0], "zoom": float(g[1]), "image": [float(v) for v in g[2:6]],
                        "view": [int(g[6]), int(g[7])]})
    return out


def last_up(before: int) -> dict | None:
    s = [x for x in states()[before:] if x["event"] == "up"]
    return s[-1] if s else None


def main() -> int:
    out, pkg = Path(sys.argv[1]), sys.argv[2]
    out.mkdir(parents=True, exist_ok=True)
    res: dict = {"checks": {}}
    files = f"/sdcard/Android/data/{pkg}/files"
    local = out / NAME
    png(local)
    try:
        adb("push", str(local), f"{files}/{NAME}", check=True)
    except RuntimeError as e:
        print(f"zoom check: not measured: could not push the test photo ({e})")
        return 3
    try:
        return run(out, pkg, res)
    finally:
        adb("shell", f"rm -f {files}/{NAME}")
        (out / "zoom_check.json").write_text(json.dumps(res, indent=1) + "\n", encoding="utf-8")


def run(out: Path, pkg: str, res: dict) -> int:
    # SELinux keeps the shell user from writing input devices on the API 35 image (avc denied { write } on
    # /dev/input/event*); the google_apis image lets adbd run as root, which may.
    if adb("shell", "id -u").strip() != "0":
        adb("root", timeout=60)
        adb("wait-for-device", timeout=90)
        time.sleep(3)
    res["root"] = adb("shell", "id -u").strip() == "0"
    if not res["root"]:
        print("zoom check: not measured: adbd cannot run as root, so raw touch events cannot be injected")
        return 3
    dv = touch_device()
    size = re.findall(r"(\d+)x(\d+)", adb("shell", "wm size"))
    if not dv or not size:
        print(f"zoom check: not measured: touch device {dv is not None}, screen size {size}")
        return 3
    dev, axes = dv
    w, h = (int(v) for v in size[-1])
    res["device"] = {"dev": dev, "axes": {hex(k): v for k, v in axes.items()}, "screen": [w, h]}
    adb("shell", f"am force-stop {pkg}")
    adb("shell", f"am start -W -n {pkg}/.MainActivity", timeout=90)
    time.sleep(6)
    # the gallery button: the clickable image left of the shutter, in the shutter's row
    live = hierarchy(out, "live", pkg)
    sh = [b for c, b in live if c == "ShutterButton"]
    gal = [b for c, b in live if c == "ImageView" and sh and b[2] <= sh[0][0] and b[1] < sh[0][3] and b[3] > sh[0][1]]
    if not gal:
        print(f"zoom check: not measured: no gallery button left of the shutter ({live})")
        return 3
    tap_centre(gal[0])
    time.sleep(3)
    cell = [n[2] for n in dump_nodes() if n[1] == NAME and n[0].endswith("ImageView")]
    if not cell:  # the grid by its hierarchy: the largest clickable image (one capture shown)
        imgs = sorted((b for c, b in hierarchy(out, "grid", pkg) if c == "ImageView"),
                      key=lambda b: (b[2] - b[0]) * (b[3] - b[1]), reverse=True)
        cell = imgs[:1]
    if not cell:
        print("zoom check: not measured: the test photo is not in the grid")
        return 3
    res["cell"] = list(cell[0])
    tap_centre(cell[0])
    time.sleep(3)
    adb("logcat", "-c")
    cx, cy = w / 2, h / 2
    g = Gesture(dev, axes, w, h)
    fails, unmeasured = [], []

    # 1. pinch out, vertical, centred
    n0 = len(states())
    g.two((cx, cy - 0.16 * h), (cx, cy - 0.40 * h), (cx, cy + 0.16 * h), (cx, cy + 0.40 * h))
    g.run("g1")
    s1 = last_up(n0)
    res["checks"]["1_pinch_out"] = s1
    if not s1 or s1["zoom"] < 1.5:
        print(f"zoom check: not measured: the pinch did not zoom ({s1})")
        return 3

    # 2. pan right twice by 90 % of the width
    n0 = len(states())
    for _ in range(2):
        g.frame(downs=[(0, 0.05 * w, cy)])
        for k in range(1, 13):
            g.frame(moves=[(0, 0.05 * w + 0.9 * w * k / 12, cy)])
        g.frame(ups=[0])
    g.run("g2")
    s2 = last_up(n0)
    res["checks"]["2_pan_right"] = s2
    if not s2:
        unmeasured.append("2: no state logged")
    elif s2["image"][0] > 0.5 or s2["image"][2] < s2["view"][0] - 0.5:
        fails.append(f"2: a gap opened at the picture's edge: image {s2['image']} on view {s2['view']}")

    # 3. pinch back to 1x around a point right of the centre
    n0 = len(states())
    g.two((0.75 * w, cy - 0.40 * h), (0.75 * w, cy - 0.1 * h), (0.75 * w, cy + 0.40 * h), (0.75 * w, cy + 0.1 * h))
    g.run("g3")
    s3 = last_up(n0)
    res["checks"]["3_pinch_back"] = s3
    if not s3 or s3["zoom"] > 1.001:
        unmeasured.append(f"3: the pinch did not reach 1x ({s3})")
    else:
        l, t, r, b = s3["image"]
        vw, vh = s3["view"]
        if abs((l + r) / 2 - vw / 2) > 1 or abs((t + b) / 2 - vh / 2) > 1:
            fails.append(f"3: at 1x the picture is off centre: image {s3['image']} on view {s3['view']}")

    # 4. pinch out, lift finger 0, move finger 1 5 px left, lift
    n0 = len(states())
    a1, b1 = (cx - 0.3 * w, cy - 0.38 * h), (cx + 0.3 * w, cy + 0.38 * h)
    g.two((cx - 0.12 * w, cy - 0.16 * h), a1, (cx + 0.12 * w, cy + 0.16 * h), b1, lift_first_only=True)
    g.frame(moves=[(1, b1[0] - 2.5, b1[1])])
    g.frame(moves=[(1, b1[0] - 5, b1[1])])
    g.frame(ups=[1])
    g.run("g4")
    s4 = states()[n0:]
    pu = [x for x in s4 if x["event"] == "pointer_up"]
    up = [x for x in s4 if x["event"] == "up"]
    res["checks"]["4_lift_one_finger"] = {"pointer_up": pu[-1] if pu else None, "up": up[-1] if up else None}
    if not pu or not up or pu[-1]["zoom"] < 1.5:
        unmeasured.append(f"4: no pinch-out state before the lift ({pu}, {up})")
    else:
        dx = up[-1]["image"][0] - pu[-1]["image"][0]
        res["checks"]["4_lift_one_finger"]["dx"] = dx
        if abs(dx + 5) > 2:
            fails.append(f"4: after the first finger lifted, a 5 px move moved the picture {dx:+.1f} px")

    adb("shell", "input keyevent 4")
    time.sleep(1)
    adb("shell", "input keyevent 4")
    res["fails"], res["unmeasured"] = fails, unmeasured
    for f in fails:
        print(f"zoom check FAIL {f}")
    for u in unmeasured:
        print(f"zoom check: not measured: {u}")
    if fails:
        return 1
    if unmeasured:
        return 3
    print("zoom check PASS: no gap after panning, centred at 1x, no jump after lifting one finger")
    return 0


if __name__ == "__main__":
    sys.exit(main())
