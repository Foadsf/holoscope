"""G-RAW-4's judge on reports shaped like the app's (raw.burst_diag), with controls that must fail."""
import copy

from holoscope.gates.raw import g_raw_4, raw_step_limit_ns

MIN_FD = 33_331_760
LIM = raw_step_limit_ns(MIN_FD, 20_000_000)  # G-RAW-1's bound at 20 ms (raw_step_bound.json)


def _report(restart_gap_ns: int | None = 66_000_000, held: int = 2, handler_ms: float = 12.0) -> dict:
    """An 8-frame burst; with restart_gap_ns, three frames before a gap restarted it (like nraw2)."""
    frames, dframes, restarts = [], [], []
    fn, t = 520, 1_000_000_000
    attempt = 0
    if restart_gap_ns is not None:
        for i in range(3):
            dframes.append({"attempt": 0, "index": i, "frame_number": fn, "t_ns": t, "latency_ms": 60.0,
                            "handler_ms": handler_ms, "held_images": held})
            fn, t = fn + 1, t + 33_300_000
        last_fn, last_t = fn - 1, t - 33_300_000
        t = last_t + restart_gap_ns
        restarts.append({"why": f"gap of {restart_gap_ns // 1_000_000} ms before frame 3", "delivered": 3,
                         "last_frame_number": last_fn, "last_t_ns": last_t, "trigger_frame_number": fn,
                         "trigger_t_ns": t, "held_images": held, "at_ns": t + 50_000_000})
        attempt = 1
    for i in range(8):
        frames.append({"index": i, "frame_number": fn, "t_ns": t, "requested_exposure_ns": 20_000_000,
                       "exposure_ns": 20_000_000, "iso": 80, "requested_iso": 80})
        dframes.append({"attempt": attempt, "index": i, "frame_number": fn, "t_ns": t, "latency_ms": 60.0,
                        "handler_ms": handler_ms, "held_images": held})
        fn, t = fn + 1, t + 33_300_000
    return {"run_id": "t", "status": "ok", "raw": {
        "min_frame_duration_ns": MIN_FD, "frames": frames, "restarts": attempt,
        "timestamp_steps_ns": [33_300_000] * 7,
        "burst_diag": {"step_limit_ns": LIM, "reader_images": 6, "held_peak": held, "frames": dframes,
                       "restarts": restarts}}}


def test_burst_without_restart_passes():
    r = g_raw_4([_report(None)])
    assert r["pass"] and r["runs"][0]["restarts"] == 0


def test_gap_restart_on_record_passes_and_is_classified():
    r = g_raw_4([_report(), _report(held=5), _report(handler_ms=40.0)])
    assert r["pass"]
    assert [x["restart_side"] for x in r["runs"]] == [["camera"], ["app"], ["app"]]


def test_missing_diagnostics_fail():
    rep = _report()
    del rep["raw"]["burst_diag"]
    assert not g_raw_4([rep])["pass"]
    rep = _report()
    del rep["raw"]["burst_diag"]["restarts"][0]["held_images"]
    assert not g_raw_4([rep])["pass"]
    rep = _report()
    rep["raw"]["restarts"] = 2  # a restart the record does not show
    assert not g_raw_4([rep])["pass"]


def test_gap_at_or_below_the_bound_must_not_have_restarted():
    assert not g_raw_4([_report(restart_gap_ns=LIM)])["pass"]
    assert g_raw_4([_report(restart_gap_ns=LIM + 1)])["pass"]


def test_limit_other_than_the_gates_fails():
    rep = _report(None)
    rep["raw"]["burst_diag"]["step_limit_ns"] = LIM + 1  # any limit but the constant's (the old 1.5 × included)
    assert not g_raw_4([rep])["pass"]


def test_delivered_step_above_the_limit_fails():
    rep = _report(None)
    rep["raw"]["timestamp_steps_ns"][3] = LIM + 1
    assert not g_raw_4([rep])["pass"]


def test_final_attempt_must_be_the_reported_frames():
    rep = _report()
    bad = copy.deepcopy(rep)
    bad["raw"]["frames"][0]["frame_number"] += 100
    assert g_raw_4([rep])["pass"] and not g_raw_4([bad])["pass"]
