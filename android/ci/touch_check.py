"""G-UX-1 on the main screen (#125): every clickable control of the app is at least 48 x 48 dp.

Usage: touch_check.py <ui.xml> <activity_top.txt> <window.txt> <package>

The controls come as in insets_check.py: the uiautomator dump, else the view hierarchy of the app's top activity. The
density comes from the window manager's dump (`... 320x640 160dpi ...`). Exit 0: every control is large enough, or not
judged (no controls or no density, said on stdout); 1: a control is smaller than 48 dp on a side.
"""
from __future__ import annotations

import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from insets_check import from_hierarchy, from_uiautomator  # noqa: E402

TOUCH_DP = 48.0


def density(window: str) -> float | None:
    m = re.search(r"\b\d+x\d+ (\d+)dpi\b", window)
    return int(m.group(1)) / 160.0 if m else None


def main(argv: list[str]) -> int:
    ui, top, window = (open(p, encoding="utf-8", errors="replace").read() for p in argv[1:4])
    pkg = argv[4]
    nodes, source = from_uiautomator(ui, pkg), "uiautomator"
    if not nodes:
        nodes, source = from_hierarchy(top, pkg), "view hierarchy"
    d = density(window)
    if not nodes or d is None:
        print(f"touch check not judged: {len(nodes)} clickable app controls ({source}), density {d}")
        return 0
    small = []
    for name, (x0, y0, x1, y1) in nodes:
        w, h = (x1 - x0) / d, (y1 - y0) / d
        if w < TOUCH_DP - 0.5 or h < TOUCH_DP - 0.5:
            small.append(f"{name} {w:.1f} x {h:.1f} dp")
    for s in small:
        print(f"below {TOUCH_DP:.0f} dp: {s}")
    print(f"touch check: {len(nodes)} clickable app controls ({source}) at {d * 160:.0f} dpi, {len(small)} too small")
    return 1 if small else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
