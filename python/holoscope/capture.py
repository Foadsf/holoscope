"""The holoscope capture format (docs/FORMAT.md): frame and sensor records, a writer byte-identical to the C++ core's
CaptureWriter, and a reader that returns frames as numpy arrays.
"""
from __future__ import annotations

import json
import math
import struct
from dataclasses import dataclass, field, fields
from pathlib import Path

import numpy as np

from .mcapio import McapWriter, read_mcap

PROFILE = "holoscope"
SCHEMA_ENCODING = "holoscope-c-struct"
MESSAGE_ENCODING = "holoscope-le"
FRAME_SCHEMA = "holoscope.FrameV1"
SENSOR_SCHEMA = "holoscope.SensorEventV1"
FRAME_MAGIC = 0x46505348
FRAME_VERSION = 1
FRAME_HEADER_BYTES = 128
SENSOR_EVENT_BYTES = 40

PIX_Y8, PIX_RAW16, PIX_NV21, PIX_RGB8 = 1, 2, 3, 4
CFA = {"RGGB": 0, "GRBG": 1, "GBRG": 2, "BGGR": 3, "MONO": 4, "NONE": 255}
FLAG_TORCH, FLAG_AE_LOCKED, FLAG_FOCUS_HELD, FLAG_OIS_ON = 1, 2, 4, 8
FLAG_FLASH_FIRED, FLAG_LIT_REQUESTED, FLAG_MANUAL_EXPOSURE = 16, 32, 64

# Must match kFrameSchemaText / kSensorSchemaText in core/src/capture.cpp character for character.
FRAME_SCHEMA_TEXT = (
    "# holoscope.FrameV1: little-endian, 128-byte header then payload_bytes of pixels\n"
    "u32 magic=0x46505348 @0; u16 version=1 @4; u16 header_size=128 @6\n"
    "i64 t_sensor_ns @8; i64 exposure_ns @16; i64 frame_duration_ns @24; i64 rolling_shutter_skew_ns @32\n"
    "i64 frame_number @40; i32 iso @48; f32 focus_distance_diopters @52; f32 focal_length_mm @56; f32 aperture @60\n"
    "u16 width @64; u16 height @66; u32 row_stride @68; u32 pixel_format @72 (1=Y8,2=RAW16,3=NV21,4=RGB8)\n"
    "u8 cfa @76 (0=RGGB,1=GRBG,2=GBRG,3=BGGR,4=mono,255=none); u8 lens_state @77 (0=stationary,1=moving,255=unknown)\n"
    "u16 white_level @78; f32 black_level[4] @80; f32 wb_gains[4] @96; u32 flags @112; u32 payload_bytes @116\n"
    "f32 gyro_norm_rad_s @120; u32 timestamp_source @124 (0=unknown,1=realtime)\n")
SENSOR_SCHEMA_TEXT = (
    "# holoscope.SensorEventV1: little-endian, 40 bytes\n"
    "i64 t_ns @0; i32 type @8 (android.hardware.Sensor TYPE_*); i32 accuracy @12; f32 values[6] @16\n")

_HDR = struct.Struct("<IHHqqqqqifffHHIIBBH4f4fIIfI")
assert _HDR.size == FRAME_HEADER_BYTES
_EVT = struct.Struct("<qii6f")
assert _EVT.size == SENSOR_EVENT_BYTES

SENSOR_TOPICS = {1: "accelerometer", 2: "magnetic_field", 4: "gyroscope", 5: "light", 9: "gravity",
                 11: "rotation_vector", 15: "game_rotation_vector", 16: "gyroscope_uncalibrated",
                 35: "accelerometer_uncalibrated"}


def sensor_topic(sensor_type: int) -> str:
    return "/sensor/" + SENSOR_TOPICS.get(sensor_type, f"type_{sensor_type}")


def payload_size(pixel_format: int, width: int, height: int) -> int:
    if width <= 0 or height <= 0:
        return 0
    return {PIX_Y8: width * height, PIX_RAW16: 2 * width * height,
            PIX_NV21: width * height + 2 * ((width + 1) // 2) * ((height + 1) // 2),
            PIX_RGB8: 3 * width * height}.get(pixel_format, 0)


@dataclass
class FrameHeader:
    t_sensor_ns: int = 0
    exposure_ns: int = 0
    frame_duration_ns: int = 0
    rolling_shutter_skew_ns: int = 0
    frame_number: int = 0
    iso: int = 0
    focus_distance_diopters: float = 0.0
    focal_length_mm: float = 0.0
    aperture: float = 0.0
    width: int = 0
    height: int = 0
    row_stride: int = 0
    pixel_format: int = PIX_Y8
    cfa: int = 255
    lens_state: int = 255
    white_level: int = 0
    black_level: list[float] = field(default_factory=lambda: [0.0] * 4)
    wb_gains: list[float] = field(default_factory=lambda: [0.0] * 4)
    flags: int = 0
    payload_bytes: int = 0
    gyro_norm_rad_s: float = 0.0
    timestamp_source: int = 0

    def encode(self) -> bytes:
        return _HDR.pack(FRAME_MAGIC, FRAME_VERSION, FRAME_HEADER_BYTES, self.t_sensor_ns, self.exposure_ns,
                         self.frame_duration_ns, self.rolling_shutter_skew_ns, self.frame_number, self.iso,
                         self.focus_distance_diopters, self.focal_length_mm, self.aperture, self.width, self.height,
                         self.row_stride, self.pixel_format, self.cfa, self.lens_state, self.white_level,
                         *self.black_level, *self.wb_gains, self.flags, self.payload_bytes, self.gyro_norm_rad_s,
                         self.timestamp_source)

    @classmethod
    def decode(cls, b: bytes) -> "FrameHeader":
        if len(b) < FRAME_HEADER_BYTES:
            raise ValueError("short frame header")
        v = _HDR.unpack_from(b, 0)
        if v[0] != FRAME_MAGIC or v[1] != FRAME_VERSION or v[2] < FRAME_HEADER_BYTES:
            raise ValueError("not a holoscope.FrameV1 header")
        h = cls(*v[3:19], list(v[19:23]), list(v[23:27]), *v[27:31])
        return h

    def to_dict(self) -> dict:
        d = {f.name: getattr(self, f.name) for f in fields(self)}
        return {k: (None if isinstance(v, float) and not math.isfinite(v) else v) for k, v in d.items()}


@dataclass
class SensorEvent:
    t_ns: int
    type: int
    accuracy: int = 0
    v: tuple[float, ...] = (0.0,) * 6

    def encode(self) -> bytes:
        vals = (list(self.v) + [0.0] * 6)[:6]
        return _EVT.pack(self.t_ns, self.type, self.accuracy, *vals)

    @classmethod
    def decode(cls, b: bytes) -> "SensorEvent":
        t, ty, acc, *vals = _EVT.unpack_from(b, 0)
        return cls(t, ty, acc, tuple(vals))


class CaptureWriter:
    """Python twin of holoscope::CaptureWriter (core/src/capture.cpp): same records, same order, same bytes."""

    def __init__(self, path: str | Path, library: str, device_json: str, session_json: str, create_time_ns: int,
                 metadata: dict[str, str]):
        self._m = McapWriter(path, PROFILE, library)
        self._fs = self._m.add_schema(FRAME_SCHEMA, SCHEMA_ENCODING, FRAME_SCHEMA_TEXT)
        self._ss = self._m.add_schema(SENSOR_SCHEMA, SCHEMA_ENCODING, SENSOR_SCHEMA_TEXT)
        self._m.add_attachment("device.json", "application/json", create_time_ns, create_time_ns, device_json.encode())
        self._m.add_attachment("session.json", "application/json", create_time_ns, create_time_ns,
                               session_json.encode())
        self._m.add_metadata("holoscope", metadata)
        self._cams: dict[str, int] = {}
        self._sensors: dict[int, int] = {}
        self.frames = 0
        self.sensor_events = 0

    def write_frame(self, camera_id: str, h: FrameHeader, pixels: bytes, publish_time_ns: int) -> None:
        if len(pixels) < h.payload_bytes:
            raise ValueError(f"{len(pixels)} pixel bytes for a payload of {h.payload_bytes}")
        if camera_id not in self._cams:
            self._cams[camera_id] = self._m.add_channel(self._fs, f"/camera/{camera_id}/image", MESSAGE_ENCODING,
                                                        {"camera_id": camera_id})
        self._m.write_message(self._cams[camera_id], h.t_sensor_ns, publish_time_ns,
                              h.encode() + bytes(pixels[:h.payload_bytes]))
        self.frames += 1

    def write_sensor(self, e: SensorEvent, publish_time_ns: int) -> None:
        if e.type not in self._sensors:
            self._sensors[e.type] = self._m.add_channel(self._ss, sensor_topic(e.type), MESSAGE_ENCODING,
                                                        {"sensor_type": str(e.type)})
        self._m.write_message(self._sensors[e.type], e.t_ns, publish_time_ns, e.encode())
        self.sensor_events += 1

    def close(self, stats_json: str, time_ns: int) -> None:
        self._m.add_attachment("stats.json", "application/json", time_ns, time_ns, stats_json.encode())
        self._m.close()


@dataclass
class Frame:
    camera_id: str
    header: FrameHeader
    payload: bytes
    publish_time_ns: int

    def image(self) -> np.ndarray:
        """Y8 -> (h, w) uint8; RAW16 -> (h, w) uint16 mosaic; NV21 -> luma (h, w); RGB8 -> (h, w, 3)."""
        h = self.header
        if h.width <= 0 or h.height <= 0:
            raise ValueError(f"frame has no size ({h.width}x{h.height})")
        if h.pixel_format == PIX_RAW16:
            bpp, need = 2, 2 * h.width
        elif h.pixel_format in (PIX_Y8, PIX_NV21):
            bpp, need = 1, h.width
        elif h.pixel_format == PIX_RGB8:
            bpp, need = 3, 3 * h.width
        else:
            raise ValueError(f"unknown pixel format {h.pixel_format}")
        if h.row_stride < need or h.row_stride % bpp:
            raise ValueError(f"row_stride {h.row_stride} is too small for a {h.width} px row "
                             f"of format {h.pixel_format}")
        if len(self.payload) < h.row_stride * h.height:
            raise ValueError(f"{len(self.payload)} payload bytes for {h.row_stride}x{h.height} rows")
        if h.pixel_format == PIX_RAW16:
            a = np.frombuffer(self.payload, dtype="<u2", count=(h.row_stride // 2) * h.height)
            return a.reshape(h.height, h.row_stride // 2)[:, :h.width]
        if h.pixel_format in (PIX_Y8, PIX_NV21):
            a = np.frombuffer(self.payload, dtype=np.uint8, count=h.row_stride * h.height)
            return a.reshape(h.height, h.row_stride)[:, :h.width]
        a = np.frombuffer(self.payload, dtype=np.uint8, count=h.row_stride * h.height)
        return a.reshape(h.height, h.row_stride)[:, :3 * h.width].reshape(h.height, h.width, 3)


@dataclass
class Capture:
    profile: str
    library: str
    device: dict
    session: dict
    stats: dict
    metadata: dict
    frames: list[Frame]
    sensors: list[SensorEvent]
    crc_ok: bool


def read_capture(path: str | Path) -> Capture:
    m = read_mcap(path)
    if m.profile != PROFILE:
        raise ValueError(f"not a holoscope capture (profile {m.profile!r})")
    frames, sensors = [], []
    for msg in sorted(m.messages, key=lambda x: (x.log_time, x.channel_id, x.sequence)):
        sid, topic, _enc, meta = m.channels[msg.channel_id]
        if sid not in m.schemas:  # schema 0: a schemaless channel; docs/FORMAT.md: skip what is not known
            continue
        name = m.schemas[sid][0]
        if name == FRAME_SCHEMA:
            frames.append(Frame(meta.get("camera_id", ""), FrameHeader.decode(msg.data),
                                msg.data[FRAME_HEADER_BYTES:], msg.publish_time))
        elif name == SENSOR_SCHEMA:
            sensors.append(SensorEvent.decode(msg.data))
    js = {}
    for k in ("device.json", "session.json", "stats.json"):
        if k not in m.attachments:
            js[k] = {}
            continue
        try:
            js[k] = json.loads(m.attachments[k].decode() or "{}")
        except (json.JSONDecodeError, UnicodeDecodeError):
            js[k] = {}  # a malformed attachment must not abort the whole capture read
    return Capture(m.profile, m.library, js["device.json"], js["session.json"], js["stats.json"],
                   m.metadata.get("holoscope", {}), frames, sensors, bool(m.data_crc_ok and m.summary_crc_ok))
