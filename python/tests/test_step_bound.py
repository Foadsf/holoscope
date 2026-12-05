"""G-RAW-1's step bound is one decision: raw_step_bound.json, read by the judges here and by the app's burst restart
(BuildConfig, android/app/build.gradle.kts). These tests are relative to that constant, except the one that pins
today's value, which a change of the constant must break (here and in the app's BurstGapTest alike)."""
from pathlib import Path

from holoscope.gates import raw

MIN_FD = 33_331_760  # camera 0, RAW16 4032x3024


def _report(max_step: int) -> dict:
    frames = [{"requested_exposure_ns": 20_000_000, "exposure_ns": 20_000_000, "iso": 80, "requested_iso": 80}] * 8
    return {"status": "ok", "raw": {"min_frame_duration_ns": MIN_FD, "frames": frames, "size": [4032, 3024],
                                    "full_size": [4032, 3024], "timestamp_steps_ns": [33_300_000] * 6 + [max_step]}}


def test_g_raw_1_boundary_is_the_constant():
    lim = raw.raw_step_limit_ns(MIN_FD)
    assert lim == min(MIN_FD * raw.RAW_STEP_NUM // raw.RAW_STEP_DEN, raw.RAW_STEP_CAP_NS)
    assert raw.g_raw_1(_report(lim))["pass"]
    assert not raw.g_raw_1(_report(lim + 1))["pass"]


def test_long_exposure_is_uncapped_outside_g_raw_1():
    e = 100_000_000
    assert raw.raw_step_limit_ns(MIN_FD, e) == e * raw.RAW_STEP_NUM // raw.RAW_STEP_DEN


def test_g_raw_4_expects_the_same_limit_as_g_raw_1():
    lim = raw.raw_step_limit_ns(MIN_FD, 20_000_000)
    assert lim == raw.g_raw_1(_report(lim))["step_limit_ns"]


def test_todays_value_pinned():
    # 6/5: GATES.md's "≤ 1.2 × the minimum frame duration". Breaks when the constant changes, on purpose.
    assert (raw.RAW_STEP_NUM, raw.RAW_STEP_DEN, raw.RAW_STEP_CAP_NS) == (6, 5, 40_000_000)
    assert raw.raw_step_limit_ns(MIN_FD) == 39_998_112


def test_the_app_reads_the_same_file():
    gradle = Path(raw.__file__).parents[3] / "android" / "app" / "build.gradle.kts"
    if gradle.exists():  # a source checkout; an installed package has no app next to it
        assert "holoscope/gates/raw_step_bound.json" in gradle.read_text(encoding="utf-8")
