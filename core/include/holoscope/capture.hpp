// holoscope: the capture contract (docs/FORMAT.md): fixed little-endian message layouts and the MCAP capture
// writer used on the phone and by the host tests. The Python twin (python/holoscope/capture.py) writes the same bytes.
// SPDX-License-Identifier: Apache-2.0
// Derived from holoscan-core (https://github.com/Foadsf/holoscan-core), Apache-2.0: the writer structure and the
// sensor event record; the frame record is new.
#pragma once

#include <cstddef>
#include <cstdint>
#include <map>
#include <string>

#include "holoscope/mcap_writer.hpp"

namespace holoscope {

constexpr const char* kCaptureProfile = "holoscope";
constexpr const char* kSchemaEncoding = "holoscope-c-struct";
constexpr const char* kMessageEncoding = "holoscope-le";
constexpr const char* kFrameSchemaName = "holoscope.FrameV1";
constexpr const char* kSensorSchemaName = "holoscope.SensorEventV1";

// Pixel formats of the frame payload. Rows are compact unless row_stride says otherwise.
enum PixelFormat : uint32_t {
    kPixY8 = 1,      // 8-bit luma
    kPixRaw16 = 2,   // Bayer mosaic, u16 little-endian per photosite (Camera2 RAW_SENSOR); see cfa
    kPixNv21 = 3,    // 8-bit Y plane, then interleaved V,U at half resolution (ceil(w/2) x ceil(h/2))
    kPixRgb8 = 4,    // 8-bit sRGB, R,G,B per pixel
};

// Colour filter arrangement of a RAW16 payload: the colours of the 2x2 tile at (0,0),(1,0),(0,1),(1,1).
enum Cfa : uint8_t { kCfaRggb = 0, kCfaGrbg = 1, kCfaGbrg = 2, kCfaBggr = 3, kCfaMono = 4, kCfaNone = 255 };

// Lens state reported in the capture result (LENS_STATE).
enum LensState : uint8_t { kLensStationary = 0, kLensMoving = 1, kLensUnknown = 255 };

enum FrameFlags : uint32_t {
    kFlagTorch = 1u << 0,          // the capture result reports FLASH_MODE TORCH
    kFlagAeLocked = 1u << 1,
    kFlagFocusHeld = 1u << 2,      // AF off and the lens stationary at the requested distance
    kFlagOisOn = 1u << 3,
    kFlagFlashFired = 1u << 4,     // FLASH_STATE FIRED
    kFlagLitRequested = 1u << 5,   // the request asked for the LED on this frame
    kFlagManualExposure = 1u << 6, // AE off: exposure and sensitivity were set by the app
};

enum TimestampSource : uint32_t { kTsUnknown = 0, kTsRealtime = 1 };

constexpr size_t kFrameHeaderBytes = 128;
constexpr uint32_t kFrameMagic = 0x46505348u;  // "HSPF" read as little-endian u32
constexpr uint16_t kFrameVersion = 1;

// 128 bytes, little-endian, packed by explicit offsets (docs/FORMAT.md). Followed by payload_bytes of pixels.
struct FrameHeaderV1 {
    int64_t t_sensor_ns = 0;               // @8  SENSOR_TIMESTAMP: start of exposure of the first row
    int64_t exposure_ns = 0;               // @16
    int64_t frame_duration_ns = 0;         // @24
    int64_t rolling_shutter_skew_ns = 0;   // @32 first to last row readout; 0 if unknown
    int64_t frame_number = 0;              // @40
    int32_t iso = 0;                       // @48 SENSOR_SENSITIVITY
    float focus_distance_diopters = 0;     // @52 LENS_FOCUS_DISTANCE as reported
    float focal_length_mm = 0;             // @56
    float aperture = 0;                    // @60 f-number
    uint16_t width = 0, height = 0;        // @64 @66 payload size in pixels
    uint32_t row_stride = 0;               // @68 bytes per payload row
    uint32_t pixel_format = kPixY8;        // @72
    uint8_t cfa = kCfaNone;                // @76
    uint8_t lens_state = kLensUnknown;     // @77
    uint16_t white_level = 0;              // @78 RAW white level (0 = not RAW)
    float black_level[4] = {0, 0, 0, 0};   // @80 per CFA position, from SENSOR_DYNAMIC_BLACK_LEVEL when reported
    float wb_gains[4] = {0, 0, 0, 0};      // @96 COLOR_CORRECTION_GAINS R, G_even, G_odd, B (0 = unknown)
    uint32_t flags = 0;                    // @112
    uint32_t payload_bytes = 0;            // @116
    float gyro_norm_rad_s = 0;             // @120 |omega| at mid-exposure; NaN when unknown
    uint32_t timestamp_source = kTsUnknown;  // @124
};

void encode_frame_header(const FrameHeaderV1& h, uint8_t out[kFrameHeaderBytes]);
bool decode_frame_header(const uint8_t* in, size_t n, FrameHeaderV1* h);
// Payload bytes a frame of this format and size needs with compact rows (0 for an unknown format).
size_t payload_size(uint32_t pixel_format, int width, int height);

// 40 bytes: one Android SensorEvent (same layout as holoscan-core).
struct SensorEventV1 {
    int64_t t_ns = 0;
    int32_t type = 0;
    int32_t accuracy = 0;
    float v[6] = {0, 0, 0, 0, 0, 0};
};

constexpr size_t kSensorEventBytes = 40;
void encode_sensor_event(const SensorEventV1& e, uint8_t out[kSensorEventBytes]);
bool decode_sensor_event(const uint8_t* in, size_t n, SensorEventV1* e);
std::string sensor_topic(int32_t type);

extern const char* const kFrameSchemaText;
extern const char* const kSensorSchemaText;

// Writes a capture file: schemas, lazily created channels, device/session attachments and a metadata record, all
// with caller-supplied timestamps so the output is reproducible.
class CaptureWriter {
public:
    bool open(const std::string& path, const std::string& library, const std::string& device_json,
              const std::string& session_json, uint64_t create_time_ns,
              const std::map<std::string, std::string>& metadata);
    // Writes one frame. h.payload_bytes must equal payload_size(h.pixel_format, h.width, h.height) — the writer
    // copies exactly that many bytes from pixels, so any other claim reads past the caller's buffer or truncates
    // the frame. Returns false on a bad header or an I/O error.
    bool write_frame(const std::string& camera_id, const FrameHeaderV1& h, const uint8_t* pixels,
                     uint64_t publish_time_ns);
    bool write_sensor(const SensorEventV1& e, uint64_t publish_time_ns);
    bool close(const std::string& stats_json, uint64_t time_ns);

    uint64_t frames() const { return frames_; }
    uint64_t sensor_events() const { return sensor_events_; }
    uint64_t bytes() const { return mcap_.bytes_written(); }
    bool is_open() const { return mcap_.is_open(); }

private:
    McapWriter mcap_;
    uint16_t frame_schema_ = 0, sensor_schema_ = 0;
    std::map<std::string, uint16_t> camera_channels_;
    std::map<int32_t, uint16_t> sensor_channels_;
    uint64_t frames_ = 0, sensor_events_ = 0;
};

}  // namespace holoscope
