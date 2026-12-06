"""G-UX-INSETS (#122): no clickable control of the app's main screen may lie on a visible navigation bar.

Usage: insets_check.py <ui.xml> <activity_top.txt> <window.txt> <package>

The controls come from the uiautomator dump when it has the app's nodes, else from the view hierarchy that
`dumpsys activity top` prints for the app's top activity (uiautomator can fail to get an idle state while the live
preview runs). The bars come from the window manager's InsetsSource frames (`dumpsys window`, API 30+). Exit 0: no
overlap, or not judged (no controls or no bar frames found, said on stdout); 1: a control lies on the bar.
"""
from __future__ import annotations

import re
import sys

Box = tuple[int, int, int, int]
VIEW = re.compile(r"^(\s*)(\S+)\{[0-9a-f]+ ([VIG.])([F.])([E.])([D.])([H.])([V.])([C.])([L.])([X.]) \S+ "
                  r"(-?\d+),(-?\d+)-(-?\d+),(-?\d+)")


def bars(window: str) -> set[Box]:
    out = set()
    for m in re.finditer(r"InsetsSource[^\n]*?type=(navigationBars|ITYPE_NAVIGATION_BAR)[^\n]*?"
                         r"frame=\[(-?\d+),(-?\d+)\]\[(-?\d+),(-?\d+)\][^\n]*?visible=true", window):
        b = tuple(int(v) for v in m.groups()[1:])
        if b[2] > b[0] and b[3] > b[1]:
            out.add(b)
    return out


def from_uiautomator(ui: str, pkg: str) -> list[tuple[str, Box]]:
    nodes = []
    for m in re.finditer(r"<node [^>]*>", ui):
        n = m.group(0)
        if f'package="{pkg}"' in n and 'clickable="true"' in n:
            d = re.search(r'content-desc="([^"]*)"', n)
            bb = re.search(r'bounds="\[(\d+),(\d+)\]\[(\d+),(\d+)\]"', n)
            if bb:
                nodes.append((d.group(1) if d else "?", tuple(int(v) for v in bb.groups())))
    return nodes


def from_hierarchy(top: str, pkg: str) -> list[tuple[str, Box]]:
    """Clickable, visible views of the app's top activity, their parent-relative bounds summed into window px."""
    nodes, stack, inside = [], [], False  # stack: (indent, abs_x, abs_y, visible)
    for line in top.splitlines():
        if line.lstrip().startswith("ACTIVITY "):
            inside = f" {pkg}/" in line
            stack = []
            continue
        if not inside:
            continue
        m = VIEW.match(line)
        if not m:
            continue
        indent = len(m.group(1))
        while stack and stack[-1][0] >= indent:
            stack.pop()
        px, py, pvis = stack[-1][1:] if stack else (0, 0, True)
        left, top_, right, bottom = (int(v) for v in m.groups()[11:15])
        x, y = px + left, py + top_
        vis = pvis and m.group(3) == "V"
        stack.append((indent, x, y, vis))
        if vis and m.group(9) == "C":
            nodes.append((m.group(2).rsplit(".", 1)[-1], (x, y, x + right - left, y + bottom - top_)))
    return nodes


def main(argv: list[str]) -> int:
    ui, top, window = (open(p, encoding="utf-8", errors="replace").read() for p in argv[1:4])
    pkg = argv[4]
    nodes, source = from_uiautomator(ui, pkg), "uiautomator"
    if not nodes:
        nodes, source = from_hierarchy(top, pkg), "view hierarchy"
    nav = bars(window)
    if not nodes or not nav:
        print(f"insets check not judged: {len(nodes)} clickable app controls ({source}), "
              f"{len(nav)} visible navigation bar frames")
        return 0
    hit = [(d, b, n) for d, b in nodes for n in nav
           if min(b[2], n[2]) > max(b[0], n[0]) and min(b[3], n[3]) > max(b[1], n[1])]
    for d, b, n in hit:
        print(f"on the navigation bar {n}: {d} {b}")
    print(f"insets check: {len(nodes)} clickable app controls ({source}), navigation bars {sorted(nav)}, "
          f"{len(hit)} overlapping")
    return 1 if hit else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
