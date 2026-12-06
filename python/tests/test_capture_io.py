"""G-TWIN-1 (format half): the Python writer and the C++ core's writer give byte-identical capture files, and the
reader recovers what was written. CI sets HOLOSCOPE_REQUIRE_NATIVE=1 so a missing native library fails instead of
skipping.
"""
import json
import math
import os

import numpy as np
import pytest

from holoscope import capture as cap
from holoscope.mcapio import read_mcap

try:
    from holoscope import native
    native.lib()
    HAVE_NATIVE = True
except Exception as e:  # noqa: BLE001
    HAVE_NATIVE = False
    WHY = str(e)

needs_native = pytest.mark.skipif(not HAVE_NATIVE and os.environ.get("HOLOSCOPE_REQUIRE_NATIVE") != "1",
                                  reason="native library not built")


def frames():
    rng = np.random.default_rng(3)
    raw = rng.integers(0, 1024, size=(6, 8), dtype=np.uint16)
    h1 = cap.FrameHeader(t_sensor_ns=1_000_000_000, exposure_ns=10_000_000, frame_duration_ns=33_333_333,
                         rolling_shutter_skew_ns=21_000_000, frame_number=7, iso=100, focus_distance_diopters=9.5,
                         focal_length_mm=4.3, aperture=1.7, width=8, height=6, row_stride=16,
                         pixel_format=cap.PIX_RAW16, cfa=cap.CFA["GRBG"], lens_state=0, white_level=1023,
                         black_level=[64.0, 64.0, 64.0, 64.0], wb_gains=[2.0, 1.0, 1.0, 1.6],
                         flags=cap.FLAG_FOCUS_HELD | cap.FLAG_TORCH, payload_bytes=96, gyro_norm_rad_s=float("nan"),
                         timestamp_source=1)
    y = rng.integers(0, 256, size=(5, 7), dtype=np.uint8)
    nv = y.tobytes() + bytes(range(2 * 4 * 3))
    h2 = cap.FrameHeader(t_sensor_ns=1_033_333_333, exposure_ns=10_000_000, frame_number=8, width=7, height=5,
                         row_stride=7, pixel_format=cap.PIX_NV21, payload_bytes=cap.payload_size(cap.PIX_NV21, 7, 5),
                         gyro_norm_rad_s=0.01)
    return [("0", h1, raw.astype("<u2").tobytes(), 1_000_100_000), ("0", h2, nv, 1_033_400_000)], raw, y


SENSORS = [cap.SensorEvent(1_000_000_500, 4, 3, (0.1, -0.2, 0.3)),
           cap.SensorEvent(1_000_002_500, 1, 3, (0.0, 9.81, 0.1)),
           cap.SensorEvent(1_000_004_500, 4, 3, (0.1, -0.2, 0.31))]
DEVICE = json.dumps({"model": "test", "cameras": {"0": {"focal_length_mm": 4.3}}})
SESSION = json.dumps({"mode": "photo", "run_id": "t1"})


def write_python(path):
    fr, _, _ = frames()
    w = cap.CaptureWriter(path, "holoscope-test", DEVICE, SESSION, 123, {"run_id": "t1"})
    for cid, h, px, pt in fr:
        w.write_frame(cid, h, px, pt)
    for e in SENSORS:
        w.write_sensor(e, e.t_ns + 10)
    w.close(json.dumps({"frames": 2}), 456)


def write_native(path):
    fr, _, _ = frames()
    w = native.NativeCaptureWriter(path, "holoscope-test", DEVICE, SESSION, 123, "t1")
    for cid, h, px, pt in fr:
        w.write_frame(cid, h.encode(), px, pt)
    for e in SENSORS:
        w.write_sensor(e.encode(), e.t_ns + 10)
    w.close(json.dumps({"frames": 2}), 456)


def test_header_layout():
    fr, _, _ = frames()
    b = fr[0][1].encode()
    assert len(b) == 128 and b[:4] == b"HSPF"
    back = cap.FrameHeader.decode(b)
    assert back.black_level == [64.0] * 4 and back.wb_gains[3] == pytest.approx(1.6)
    assert math.isnan(back.gyro_norm_rad_s) and back.to_dict()["gyro_norm_rad_s"] is None
    with pytest.raises(ValueError):
        cap.FrameHeader.decode(b"XXXX" + b[4:])


def test_python_round_trip(tmp_path):
    p = tmp_path / "py.mcap"
    write_python(p)
    c = cap.read_capture(p)
    _, raw, y = frames()
    assert c.crc_ok and c.profile == "holoscope" and c.metadata == {"run_id": "t1"}
    assert c.session["mode"] == "photo" and c.stats["frames"] == 2
    assert len(c.frames) == 2 and len(c.sensors) == 3
    assert np.array_equal(c.frames[0].image(), raw)
    assert np.array_equal(c.frames[1].image(), y)
    assert c.sensors[1].type == 1 and c.sensors[1].v[1] == pytest.approx(9.81)
    m = read_mcap(p)
    assert sorted(ch[1] for ch in m.channels.values()) == ["/camera/0/image", "/sensor/accelerometer",
                                                         "/sensor/gyroscope"]


@needs_native
def test_native_and_python_bytes_identical(tmp_path):
    a, b = tmp_path / "py.mcap", tmp_path / "native.mcap"
    write_python(a)
    write_native(b)
    assert a.read_bytes() == b.read_bytes()


@needs_native
def test_negative_control_detects_a_one_byte_change(tmp_path):
    a, b = tmp_path / "py.mcap", tmp_path / "native.mcap"
    write_python(a)
    fr, _, _ = frames()
    w = native.NativeCaptureWriter(b, "holoscope-test", DEVICE, SESSION, 123, "t1")
    for cid, h, px, pt in fr:
        h.iso += 1
        w.write_frame(cid, h.encode(), px, pt)
    w.close("{}", 456)
    assert a.read_bytes() != b.read_bytes()


@needs_native
def test_native_modified_laplacian_matches_numpy():
    rng = np.random.default_rng(1)
    img = rng.integers(0, 256, size=(37, 53), dtype=np.uint8)
    p = np.pad(img.astype(np.int32), 1, mode="edge")
    c = p[1:-1, 1:-1]
    ref = np.abs(2 * c - p[1:-1, :-2] - p[1:-1, 2:]) + np.abs(2 * c - p[:-2, 1:-1] - p[2:, 1:-1])
    assert np.array_equal(native.modified_laplacian(img), ref)


def test_reader_skips_channels_without_or_with_an_unknown_schema(tmp_path):
    """Issue #101: docs/FORMAT.md, a reader skips channels whose schema it does not know; schema_id 0 is MCAP's
    schemaless channel. read_capture raised KeyError on both."""
    p = tmp_path / "extra.mcap"
    fr, raw, _ = frames()
    w = cap.CaptureWriter(p, "holoscope-test", DEVICE, SESSION, 123, {"run_id": "t1"})
    for cid, h, px, pt in fr:
        w.write_frame(cid, h, px, pt)
    c0 = w._m.add_channel(0, "/extra/schemaless", "raw", {})
    w._m.write_message(c0, 1_000_000_001, 1_000_000_001, b"abc")
    s = w._m.add_schema("other.Unknown", "raw", b"")
    c1 = w._m.add_channel(s, "/extra/unknown", "raw", {})
    w._m.write_message(c1, 1_000_000_002, 1_000_000_002, b"def")
    w.close(json.dumps({"frames": 2}), 456)
    c = cap.read_capture(p)
    assert len(c.frames) == 2 and np.array_equal(c.frames[0].image(), raw)


def test_writer_refuses_a_short_payload(tmp_path):
    """Issue #101: write_frame cut the pixels to payload_bytes but wrote a shorter payload when fewer were given."""
    fr, _, _ = frames()
    cid, h, px, pt = fr[0]
    w = cap.CaptureWriter(tmp_path / "short.mcap", "holoscope-test", DEVICE, SESSION, 123, {"run_id": "t1"})
    with pytest.raises(ValueError):
        w.write_frame(cid, h, px[:-1], pt)
    w.close("{}", 456)


@needs_native
def test_native_writer_refuses_a_short_payload(tmp_path):
    """The native writer reads payload_bytes from the pointer it is given: a short buffer must not reach it."""
    fr, _, _ = frames()
    cid, h, px, pt = fr[0]
    w = native.NativeCaptureWriter(tmp_path / "short_n.mcap", "holoscope-test", DEVICE, SESSION, 123, "t1")
    with pytest.raises(ValueError):
        w.write_frame(cid, h.encode(), px[:-1], pt)
    w.close("{}", 456)
