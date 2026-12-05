"""Frame tags of a light_interleave run with a heart-rate LED (CaptureRecord, Lights.Hrm).

The app switches the LED every half_ms and logs each switch in light_<run>.csv (t_ns, kind: 1 on, 0 off, 2 first
sensor event after on; elapsedRealtimeNanos, the camera's REALTIME clock). A frame is tagged lit when its whole
exposure, from its first row's start to its last row's end, lies after an "on" and before the next "off"; unlit when
it lies wholly in an off interval (before the first "on" counts as off); and transition otherwise. This is the app's
tag, written down once here so the judge and the twin use the same rule.
"""
from __future__ import annotations

from pathlib import Path

LIT, UNLIT, TRANSITION = 1, 0, -1


def read_switches(path: str | Path) -> list[tuple[int, int]]:
    """(t_ns, kind) rows of light_<run>.csv in time order; kind 2 (first sensor event) is kept for reporting."""
    rows = []
    for line in Path(path).read_text(encoding="utf-8").splitlines()[1:]:
        if line.strip():
            t, k = line.split(",")
            rows.append((int(t), int(k)))
    return sorted(rows)


def on_intervals(switches: list[tuple[int, int]]) -> list[tuple[int, int]]:
    """[t_on, t_off) intervals of the LED as switched (an "on" with no later "off" runs to the end of time)."""
    out, start = [], None
    for t, k in switches:
        if k == 1 and start is None:
            start = t
        elif k == 0 and start is not None:
            out.append((start, t))
            start = None
    if start is not None:
        out.append((start, 2 ** 62))
    return out


def frame_tag(t0: int, t1: int, intervals: list[tuple[int, int]]) -> int:
    """LIT if [t0, t1] lies inside one on interval, UNLIT if it overlaps none, TRANSITION otherwise."""
    for a, b in intervals:
        if a <= t0 and t1 < b:
            return LIT
        if t0 < b and t1 >= a:
            return TRANSITION
    return UNLIT


def tags(frames: list[tuple[int, int, int]], switches: list[tuple[int, int]]) -> list[int]:
    """frames: (t_sensor_ns of the first row's exposure start, exposure_ns, rolling-shutter skew_ns) per frame."""
    iv = on_intervals(switches)
    return [frame_tag(t, t + skew + exp, iv) for t, exp, skew in frames]
