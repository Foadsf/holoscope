// SPDX-License-Identifier: Apache-2.0
// Derived from holoscan-core (https://github.com/Foadsf/holoscan-core), Apache-2.0.
#include "holoscope/capture.hpp"

#include <cstring>

namespace holoscope {
namespace {

template <typename T>
void put(uint8_t* base, size_t off, T v) {
    std::memcpy(base + off, &v, sizeof v);
}
template <typename T>
T get(const uint8_t* base, size_t off) {
    T v;
    std::memcpy(&v, base + off, sizeof v);
    return v;
}

}  // namespace

const char* const kFrameSchemaText =
    "# holoscope.FrameV1: little-endian, 128-byte header then payload_bytes of pixels\n"
    "u32 magic=0x46505348 @0; u16 version=1 @4; u16 header_size=128 @6\n"
    "i64 t_sensor_ns @8; i64 exposure_ns @16; i64 frame_duration_ns @24; i64 rolling_shutter_skew_ns @32\n"
    "i64 frame_number @40; i32 iso @48; f32 focus_distance_diopters @52; f32 focal_length_mm @56; f32 aperture @60\n"
    "u16 width @64; u16 height @66; u32 row_stride @68; u32 pixel_format @72 (1=Y8,2=RAW16,3=NV21,4=RGB8)\n"
    "u8 cfa @76 (0=RGGB,1=GRBG,2=GBRG,3=BGGR,4=mono,255=none); u8 lens_state @77 (0=stationary,1=moving,255=unknown)\n"
    "u16 white_level @78; f32 black_level[4] @80; f32 wb_gains[4] @96; u32 flags @112; u32 payload_bytes @116\n"
    "f32 gyro_norm_rad_s @120; u32 timestamp_source @124 (0=unknown,1=realtime)\n";

const char* const kSensorSchemaText =
    "# holoscope.SensorEventV1: little-endian, 40 bytes\n"
    "i64 t_ns @0; i32 type @8 (android.hardware.Sensor TYPE_*); i32 accuracy @12; f32 values[6] @16\n";

void encode_frame_header(const FrameHeaderV1& h, uint8_t out[kFrameHeaderBytes]) {
    std::memset(out, 0, kFrameHeaderBytes);
    put<uint32_t>(out, 0, kFrameMagic);
    put<uint16_t>(out, 4, kFrameVersion);
    put<uint16_t>(out, 6, static_cast<uint16_t>(kFrameHeaderBytes));
    put<int64_t>(out, 8, h.t_sensor_ns);
    put<int64_t>(out, 16, h.exposure_ns);
    put<int64_t>(out, 24, h.frame_duration_ns);
    put<int64_t>(out, 32, h.rolling_shutter_skew_ns);
    put<int64_t>(out, 40, h.frame_number);
    put<int32_t>(out, 48, h.iso);
    put<float>(out, 52, h.focus_distance_diopters);
    put<float>(out, 56, h.focal_length_mm);
    put<float>(out, 60, h.aperture);
    put<uint16_t>(out, 64, h.width);
    put<uint16_t>(out, 66, h.height);
    put<uint32_t>(out, 68, h.row_stride);
    put<uint32_t>(out, 72, h.pixel_format);
    put<uint8_t>(out, 76, h.cfa);
    put<uint8_t>(out, 77, h.lens_state);
    put<uint16_t>(out, 78, h.white_level);
    for (int i = 0; i < 4; ++i) put<float>(out, 80 + 4 * static_cast<size_t>(i), h.black_level[i]);
    for (int i = 0; i < 4; ++i) put<float>(out, 96 + 4 * static_cast<size_t>(i), h.wb_gains[i]);
    put<uint32_t>(out, 112, h.flags);
    put<uint32_t>(out, 116, h.payload_bytes);
    put<float>(out, 120, h.gyro_norm_rad_s);
    put<uint32_t>(out, 124, h.timestamp_source);
}

bool decode_frame_header(const uint8_t* in, size_t n, FrameHeaderV1* h) {
    if (!in || !h || n < kFrameHeaderBytes || get<uint32_t>(in, 0) != kFrameMagic ||
        get<uint16_t>(in, 4) != kFrameVersion || get<uint16_t>(in, 6) < kFrameHeaderBytes)
        return false;
    h->t_sensor_ns = get<int64_t>(in, 8);
    h->exposure_ns = get<int64_t>(in, 16);
    h->frame_duration_ns = get<int64_t>(in, 24);
    h->rolling_shutter_skew_ns = get<int64_t>(in, 32);
    h->frame_number = get<int64_t>(in, 40);
    h->iso = get<int32_t>(in, 48);
    h->focus_distance_diopters = get<float>(in, 52);
    h->focal_length_mm = get<float>(in, 56);
    h->aperture = get<float>(in, 60);
    h->width = get<uint16_t>(in, 64);
    h->height = get<uint16_t>(in, 66);
    h->row_stride = get<uint32_t>(in, 68);
    h->pixel_format = get<uint32_t>(in, 72);
    h->cfa = get<uint8_t>(in, 76);
    h->lens_state = get<uint8_t>(in, 77);
    h->white_level = get<uint16_t>(in, 78);
    for (int i = 0; i < 4; ++i) h->black_level[i] = get<float>(in, 80 + 4 * static_cast<size_t>(i));
    for (int i = 0; i < 4; ++i) h->wb_gains[i] = get<float>(in, 96 + 4 * static_cast<size_t>(i));
    h->flags = get<uint32_t>(in, 112);
    h->payload_bytes = get<uint32_t>(in, 116);
    h->gyro_norm_rad_s = get<float>(in, 120);
    h->timestamp_source = get<uint32_t>(in, 124);
    return true;
}

size_t payload_size(uint32_t pixel_format, int width, int height) {
    if (width <= 0 || height <= 0) return 0;
    const size_t w = static_cast<size_t>(width), hh = static_cast<size_t>(height);
    switch (pixel_format) {
        case kPixY8: return w * hh;
        case kPixRaw16: return 2 * w * hh;
        case kPixNv21: return w * hh + 2 * ((w + 1) / 2) * ((hh + 1) / 2);
        case kPixRgb8: return 3 * w * hh;
        default: return 0;
    }
}

void encode_sensor_event(const SensorEventV1& e, uint8_t out[kSensorEventBytes]) {
    put<int64_t>(out, 0, e.t_ns);
    put<int32_t>(out, 8, e.type);
    put<int32_t>(out, 12, e.accuracy);
    for (int i = 0; i < 6; ++i) put<float>(out, 16 + 4 * static_cast<size_t>(i), e.v[i]);
}

bool decode_sensor_event(const uint8_t* in, size_t n, SensorEventV1* e) {
    if (!in || !e || n < kSensorEventBytes) return false;
    e->t_ns = get<int64_t>(in, 0);
    e->type = get<int32_t>(in, 8);
    e->accuracy = get<int32_t>(in, 12);
    for (int i = 0; i < 6; ++i) e->v[i] = get<float>(in, 16 + 4 * static_cast<size_t>(i));
    return true;
}

std::string sensor_topic(int32_t type) {
    switch (type) {
        case 1: return "/sensor/accelerometer";
        case 2: return "/sensor/magnetic_field";
        case 4: return "/sensor/gyroscope";
        case 5: return "/sensor/light";
        case 9: return "/sensor/gravity";
        case 11: return "/sensor/rotation_vector";
        case 15: return "/sensor/game_rotation_vector";
        case 16: return "/sensor/gyroscope_uncalibrated";
        case 35: return "/sensor/accelerometer_uncalibrated";
        default: return "/sensor/type_" + std::to_string(type);
    }
}

bool CaptureWriter::open(const std::string& path, const std::string& library, const std::string& device_json,
                         const std::string& session_json, uint64_t create_time_ns,
                         const std::map<std::string, std::string>& metadata) {
    if (!mcap_.open(path, kCaptureProfile, library)) return false;
    frame_schema_ = mcap_.add_schema(kFrameSchemaName, kSchemaEncoding, kFrameSchemaText);
    sensor_schema_ = mcap_.add_schema(kSensorSchemaName, kSchemaEncoding, kSensorSchemaText);
    mcap_.add_attachment("device.json", "application/json", create_time_ns, create_time_ns, device_json);
    mcap_.add_attachment("session.json", "application/json", create_time_ns, create_time_ns, session_json);
    mcap_.add_metadata("holoscope", metadata);
    return frame_schema_ != 0 && sensor_schema_ != 0 && !mcap_.failed();
}

bool CaptureWriter::write_frame(const std::string& camera_id, const FrameHeaderV1& h, const uint8_t* pixels,
                                uint64_t publish_time_ns) {
    if (h.payload_bytes && !pixels) return false;
    // The writer copies exactly payload_bytes from pixels, so the header must describe the payload the
    // format/dimensions imply (docs/FORMAT.md: the app writes compact rows). A larger claim reads past the
    // caller's buffer into the file (CO-2); a smaller one truncates the frame.
    if (h.payload_bytes != payload_size(h.pixel_format, h.width, h.height)) return false;
    auto it = camera_channels_.find(camera_id);
    if (it == camera_channels_.end()) {
        const uint16_t ch = mcap_.add_channel(frame_schema_, "/camera/" + camera_id + "/image", kMessageEncoding,
                                              {{"camera_id", camera_id}});
        if (!ch) return false;
        it = camera_channels_.emplace(camera_id, ch).first;
    }
    uint8_t hdr[kFrameHeaderBytes];
    encode_frame_header(h, hdr);
    const bool ok = mcap_.write_message(it->second, static_cast<uint64_t>(h.t_sensor_ns), publish_time_ns, hdr,
                                        sizeof hdr, pixels, h.payload_bytes);
    if (ok) ++frames_;
    return ok;
}

bool CaptureWriter::write_sensor(const SensorEventV1& e, uint64_t publish_time_ns) {
    auto it = sensor_channels_.find(e.type);
    if (it == sensor_channels_.end()) {
        const uint16_t ch = mcap_.add_channel(sensor_schema_, sensor_topic(e.type), kMessageEncoding,
                                              {{"sensor_type", std::to_string(e.type)}});
        if (!ch) return false;
        it = sensor_channels_.emplace(e.type, ch).first;
    }
    uint8_t buf[kSensorEventBytes];
    encode_sensor_event(e, buf);
    const bool ok = mcap_.write_message(it->second, static_cast<uint64_t>(e.t_ns), publish_time_ns, buf, sizeof buf);
    if (ok) ++sensor_events_;
    return ok;
}

bool CaptureWriter::close(const std::string& stats_json, uint64_t time_ns) {
    if (!mcap_.is_open()) return false;
    mcap_.add_attachment("stats.json", "application/json", time_ns, time_ns, stats_json);
    return mcap_.close();
}

}  // namespace holoscope
