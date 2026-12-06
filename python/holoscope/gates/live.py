"""G-LIVE judge: reads the app's ``live_<run>.csv`` (LiveStats) and decides G-LIVE-1 and G-LIVE-2 (docs/GATES.md).

    python -m holoscope.gates.live live_R.csv [--report report_R.json] [--out result.json]

Method, as GATES.md fixes it: the display time of a frame is its present time (EGL_ANDROID_get_frame_timestamps
DISPLAY_PRESENT) where the device supports it, else its buffer swap. Where present times are supported, fewer than 90 %
matched frames cannot pass. Latency runs from the sensor timestamp (start of exposure) to that display time. The last
composition start (EGL_LAST_COMPOSITION_START_TIME) is reported beside it as supplementary evidence: it is a lower
bound of the present time on devices without DISPLAY_PRESENT, so a latency above the threshold by composition start
fails for certain; it never makes a run pass.

``summarize`` gives the same numbers as LiveStats.summarize in the app (nearest-rank percentiles).
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import math
import sys
from pathlib import Path
from typing import Any

COLUMNS = ("sensor_ns", "draw_ns", "swap_ns", "frame_id", "present_ns", "latch_ns", "composition_ns")
MIN_SECONDS = 60.0
MIN_PREVIEW = (1280, 960)
TEST_PHONE_PREVIEW = (1920, 1440)
RATE_FRACTION, INTERVAL_FACTOR = 0.97, 1.2
LATENCY_MEDIAN_MS, LATENCY_P95_MS = 70.0, 100.0
MIN_MATCHED = 0.90


def percentile(v: list[float], p: float) -> float:
    """Nearest rank, the same definition as LiveStats.percentile."""
    if not v:
        return math.nan
    s = sorted(v)
    k = math.ceil(p / 100.0 * len(s)) - 1
    return s[max(0, min(len(s) - 1, k))]


def read_rows_text(text: str) -> list[dict[str, int]]:
    r = csv.DictReader(io.StringIO(text))
    missing = [c for c in COLUMNS if c not in (r.fieldnames or [])]
    if missing:
        raise ValueError(f"live CSV lacks columns {missing}")
    return [{c: int(row[c]) for c in COLUMNS} for row in r]


def read_rows(path: str | Path) -> list[dict[str, int]]:
    return read_rows_text(Path(path).read_text(encoding="utf-8"))


def _nan_none(x: float) -> float | None:
    return None if x is None or (isinstance(x, float) and math.isnan(x)) else x


def summarize(rows: list[dict[str, int]]) -> dict[str, Any]:
    """The report's ``live`` block (MainActivity live_bench)."""
    n = len(rows)
    out: dict[str, Any] = {"frames": n}
    if n < 3:
        return {**out, "drawn_fps_median": None, "interval_p95_ms": None, "latency_median_ms": None,
                "latency_p95_ms": None, "matched_fraction": 0, "egl_query_error": 0,
                "composition_latency_median_ms": None, "composition_latency_p95_ms": None,
                "composition_interval_p95_ms": None, "pace_delay_ms": 0}
    shown = [r["present_ns"] if r["present_ns"] > 0 else r["swap_ns"] for r in rows]
    dt = [(b - a) / 1e6 for a, b in zip(shown, shown[1:])]
    lat = [(r["present_ns"] - r["sensor_ns"]) / 1e6 for r in rows if r["present_ns"] > 0]
    cl, ci, prev = [], [], -1
    for r in rows:
        c = r["composition_ns"]
        if c > 0:
            cl.append((c - r["sensor_ns"]) / 1e6)
            if prev > 0:
                ci.append((c - prev) / 1e6)
            prev = c
        else:
            prev = -1
    med = percentile(dt, 50)
    return {**out, "drawn_fps_median": 1000.0 / med if med > 0 else None, "interval_p95_ms": percentile(dt, 95),
            "latency_median_ms": _nan_none(percentile(lat, 50)), "latency_p95_ms": _nan_none(percentile(lat, 95)),
            "matched_fraction": len(lat) / n, "egl_query_error": 0,
            "composition_latency_median_ms": _nan_none(percentile(cl, 50)),
            "composition_latency_p95_ms": _nan_none(percentile(cl, 95)),
            "composition_interval_p95_ms": _nan_none(percentile(ci, 95)), "pace_delay_ms": 0}


def _size(s: Any) -> tuple[int, int] | None:
    try:
        w, h = str(s).lower().split("x")
        return int(w), int(h)
    except (ValueError, AttributeError):
        return None


def judge(rows: list[dict[str, int]], report: dict[str, Any] | None = None) -> dict[str, Any]:
    """Verdicts for G-LIVE-1 and G-LIVE-2 with every number they rest on."""
    if len(rows) < 3:
        raise ValueError("fewer than 3 frames")
    params = (report or {}).get("params", {})
    support = params.get("egl_timestamp_support")
    present_supported = bool(support & (1 << 6)) if isinstance(support, int) else any(r["present_ns"] > 0 for r in rows)
    matched = sum(1 for r in rows if r["present_ns"] > 0) / len(rows)
    source = "present" if present_supported else "swap"
    key = "present_ns" if present_supported else "swap_ns"
    use = [r for r in rows if r[key] > 0]
    shown = [r[key] for r in use]
    dt = [(b - a) / 1e6 for a, b in zip(shown, shown[1:])]
    sensor = [r["sensor_ns"] for r in rows]
    period_ms = percentile([(b - a) / 1e6 for a, b in zip(sensor, sensor[1:])], 50)
    # a zero median interval (repeated timestamps) has no rate: NaN, and the comparisons below then fail
    stream_fps = 1000.0 / period_ms if period_ms > 0 else math.nan
    duration_s = (sensor[-1] - sensor[0]) / 1e9 + period_ms / 1000.0  # time the recorded frames cover
    lat = [(r[key] - r["sensor_ns"]) / 1e6 for r in use]
    med_dt = percentile(dt, 50)
    fps = 1000.0 / med_dt if med_dt > 0 else math.nan
    iv95 = percentile(dt, 95)
    lat50, lat95 = percentile(lat, 50), percentile(lat, 95)
    preview = _size(params.get("preview"))
    peaking = params.get("peaking")
    conditions = {
        "duration_s": duration_s, "duration_ok": duration_s >= MIN_SECONDS,
        "preview": params.get("preview"),
        "preview_ok": None if preview is None else preview[0] * preview[1] >= MIN_PREVIEW[0] * MIN_PREVIEW[1],
        "preview_is_test_phone_size": None if preview is None else tuple(preview) == TEST_PHONE_PREVIEW,
        "peaking": peaking, "present_supported": present_supported, "matched_fraction": matched,
        "matched_ok": (matched >= MIN_MATCHED) if present_supported else None,
    }
    blocked = [k for k in ("duration_ok", "preview_ok", "matched_ok") if conditions[k] is False]
    if peaking is False:
        blocked.append("peaking_off")
    g1_pass = fps >= RATE_FRACTION * stream_fps and iv95 <= INTERVAL_FACTOR * period_ms
    g2_pass = lat50 <= LATENCY_MEDIAN_MS and lat95 <= LATENCY_P95_MS
    cl = [(r["composition_ns"] - r["sensor_ns"]) / 1e6 for r in rows if r["composition_ns"] > 0]
    s = summarize(rows)
    return {
        "schema": "holoscope.gate/1", "gate": "G-LIVE", "display_time_source": source,
        "stream_fps": _nan_none(stream_fps), "frame_period_ms": period_ms, "conditions": conditions, "blocked_by": blocked,
        "G-LIVE-1": {"displayed_fps_median": _nan_none(fps), "threshold_fps": _nan_none(RATE_FRACTION * stream_fps),
                     "interval_p95_ms": iv95, "threshold_interval_ms": INTERVAL_FACTOR * period_ms,
                     "verdict": "PASS" if g1_pass and not blocked else "FAIL"},
        "G-LIVE-2": {"latency_median_ms": lat50, "latency_p95_ms": lat95, "threshold_median_ms": LATENCY_MEDIAN_MS,
                     "threshold_p95_ms": LATENCY_P95_MS, "verdict": "PASS" if g2_pass and not blocked else "FAIL"},
        "supplementary": {
            "note": "last composition start: a lower bound of the present time; never used to pass",
            "composition_interval_p95_ms": s["composition_interval_p95_ms"],
            "composition_latency_median_ms": _nan_none(percentile(cl, 50)),
            "composition_latency_p95_ms": _nan_none(percentile(cl, 95)),
            "draw_latency_median_ms": percentile([(r["draw_ns"] - r["sensor_ns"]) / 1e6 for r in rows], 50),
            "swap_minus_draw_median_ms": percentile([(r["swap_ns"] - r["draw_ns"]) / 1e6 for r in rows], 50),
        },
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("csv", type=Path)
    ap.add_argument("--report", type=Path, help="report_<run>.json of the same run (preview size, peaking, EGL mask)")
    ap.add_argument("--out", type=Path, help="write the verdict JSON here")
    a = ap.parse_args(argv)
    report = json.loads(a.report.read_text(encoding="utf-8")) if a.report else None
    res = judge(read_rows(a.csv), report)
    res["input"] = {"csv": a.csv.name, "report": a.report.name if a.report else None}
    text = json.dumps(res, indent=1, default=float)
    if a.out:
        a.out.write_text(text + "\n", encoding="utf-8", newline="\n")
    print(text)
    return 0 if all(res[g]["verdict"] == "PASS" for g in ("G-LIVE-1", "G-LIVE-2")) else 1


if __name__ == "__main__":
    sys.exit(main())
