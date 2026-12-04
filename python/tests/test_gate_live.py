"""G-LIVE judge: summary numbers, verdicts on both sides of every threshold, and the method's fallbacks."""
from __future__ import annotations

import pytest

from holoscope.gates.live import judge, read_rows_text, summarize

HEADER = "sensor_ns,draw_ns,swap_ns,frame_id,present_ns,latch_ns,composition_ns\n"
PARAMS = {"preview": "1440x1080", "peaking": True}


def csv_text(n: int = 1802, period_ms: float = 33.333, ready_ms: float = 60.0, jitter_every: int = 0,
             jitter_ms: float = 0.0, present: bool = False, present_ms: float = 20.0) -> str:
    lines = [HEADER]
    for i in range(n):
        s = 10**12 + int(i * period_ms * 1e6)
        sw = s + int(ready_ms * 1e6) + (int(jitter_ms * 1e6) if jitter_every and i % jitter_every == 0 else 0)
        p = sw + int(present_ms * 1e6) if present else -1
        lines.append(f"{s},{sw - 5_000_000},{sw},{i + 1},{p},{sw + 8_000_000},{sw + 8_400_000}\n")
    return "".join(lines)


def run(text: str, support: int | None = 447, **params) -> dict:
    p = {**PARAMS, **params}
    if support is not None:
        p["egl_timestamp_support"] = support
    return judge(read_rows_text(text), {"params": p})


def test_steady_fast_stream_passes_both():
    r = run(csv_text(ready_ms=60.0))
    assert r["display_time_source"] == "swap"
    assert r["G-LIVE-1"]["verdict"] == "PASS" and r["G-LIVE-2"]["verdict"] == "PASS"
    assert r["conditions"]["duration_s"] >= 60.0


def test_latency_over_threshold_fails():  # negative control for G-LIVE-2
    r = run(csv_text(ready_ms=71.0))
    assert r["G-LIVE-1"]["verdict"] == "PASS" and r["G-LIVE-2"]["verdict"] == "FAIL"


def test_p95_latency_threshold():
    r = run(csv_text(ready_ms=60.0, jitter_every=10, jitter_ms=41.0))  # 10 % of frames at 101 ms
    assert r["G-LIVE-2"]["latency_p95_ms"] > 100.0 and r["G-LIVE-2"]["verdict"] == "FAIL"


def test_interval_jitter_fails_rate_gate():  # negative control for G-LIVE-1
    r = run(csv_text(jitter_every=8, jitter_ms=10.0))
    assert r["G-LIVE-1"]["interval_p95_ms"] > 40.0 and r["G-LIVE-1"]["verdict"] == "FAIL"


def test_short_run_is_blocked():
    r = run(csv_text(n=1700))
    assert "duration_ok" in r["blocked_by"]
    assert r["G-LIVE-1"]["verdict"] == "FAIL" and r["G-LIVE-2"]["verdict"] == "FAIL"


def test_small_preview_and_peaking_off_are_blocked():
    assert "preview_ok" in run(csv_text(), preview="640x480")["blocked_by"]
    assert "peaking_off" in run(csv_text(), peaking=False)["blocked_by"]


def test_present_times_used_when_supported():
    r = run(csv_text(ready_ms=40.0, present=True, present_ms=25.0), support=447 | (1 << 6))
    assert r["display_time_source"] == "present"
    assert r["G-LIVE-2"]["latency_median_ms"] == pytest.approx(65.0, abs=0.01)


def test_unmatched_present_times_block_the_run():
    r = run(csv_text(ready_ms=40.0, present=False), support=447 | (1 << 6))
    assert r["conditions"]["matched_ok"] is False and "matched_ok" in r["blocked_by"]


def test_summary_matches_app_definitions():
    s = summarize(read_rows_text(csv_text(ready_ms=60.0)))
    assert s["frames"] == 1802 and s["matched_fraction"] == 0
    assert s["drawn_fps_median"] == pytest.approx(30.0, rel=1e-3)
    assert s["latency_median_ms"] is None  # the app reports latency only from present times
    assert s["composition_latency_median_ms"] == pytest.approx(68.4, abs=0.01)


def test_missing_column_is_an_error():
    with pytest.raises(ValueError):
        read_rows_text("sensor_ns,draw_ns\n1,2\n")
