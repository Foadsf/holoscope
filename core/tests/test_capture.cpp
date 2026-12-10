// Capture format: the header layout matches docs/FORMAT.md offsets, round-trips, and the written file is a
// framed MCAP. --corrupt flips one header byte after encoding: the offset checks must then fail.
// SPDX-License-Identifier: Apache-2.0
#include <cmath>
#include <cstdio>
#include <cstring>
#include <string>
#include <vector>

#include "check.hpp"
#include "holoscope/capture.hpp"

using namespace holoscope;

template <typename T>
static T at(const uint8_t* b, size_t off) {
    T v;
    std::memcpy(&v, b + off, sizeof v);
    return v;
}

int main(int argc, char** argv) {
    const bool corrupt = check::has_flag(argc, argv, "--corrupt");
    const std::string dir = argc > 1 && argv[1][0] != '-' ? argv[1] : ".";

    FrameHeaderV1 h;
    h.t_sensor_ns = 123456789012345;
    h.exposure_ns = 10000000;
    h.frame_duration_ns = 33333333;
    h.rolling_shutter_skew_ns = 21000000;
    h.frame_number = 42;
    h.iso = 100;
    h.focus_distance_diopters = 9.5f;
    h.focal_length_mm = 4.3f;
    h.aperture = 1.7f;
    h.width = 6;
    h.height = 4;
    h.row_stride = 12;
    h.pixel_format = kPixRaw16;
    h.cfa = kCfaGrbg;
    h.lens_state = kLensStationary;
    h.white_level = 1023;
    for (int i = 0; i < 4; ++i) {
        h.black_level[i] = 64.0f + i;
        h.wb_gains[i] = 1.0f + 0.5f * i;
    }
    h.flags = kFlagTorch | kFlagFocusHeld | kFlagLitRequested;
    h.payload_bytes = static_cast<uint32_t>(payload_size(kPixRaw16, 6, 4));
    h.gyro_norm_rad_s = 0.0125f;
    h.timestamp_source = kTsRealtime;

    uint8_t b[kFrameHeaderBytes];
    encode_frame_header(h, b);
    if (corrupt) b[52] ^= 0x40;
    CHECK(at<uint32_t>(b, 0) == 0x46505348u);
    CHECK(std::memcmp(b, "HSPF", 4) == 0);
    CHECK(at<uint16_t>(b, 4) == 1 && at<uint16_t>(b, 6) == 128);
    CHECK(at<int64_t>(b, 8) == h.t_sensor_ns);
    CHECK(at<int64_t>(b, 40) == 42);
    CHECK(at<int32_t>(b, 48) == 100);
    CHECK(at<float>(b, 52) == 9.5f);
    CHECK(at<float>(b, 60) == 1.7f);
    CHECK(at<uint16_t>(b, 64) == 6 && at<uint16_t>(b, 66) == 4);
    CHECK(at<uint32_t>(b, 72) == kPixRaw16);
    CHECK(b[76] == kCfaGrbg && b[77] == kLensStationary);
    CHECK(at<uint16_t>(b, 78) == 1023);
    CHECK(at<float>(b, 80) == 64.0f && at<float>(b, 92) == 67.0f);
    CHECK(at<float>(b, 108) == 2.5f);
    CHECK(at<uint32_t>(b, 112) == h.flags);
    CHECK(at<uint32_t>(b, 116) == 48);
    CHECK(at<uint32_t>(b, 124) == 1);

    FrameHeaderV1 r;
    CHECK(decode_frame_header(b, sizeof b, &r));
    CHECK(r.focus_distance_diopters == h.focus_distance_diopters);
    CHECK(r.black_level[3] == h.black_level[3] && r.wb_gains[1] == h.wb_gains[1]);
    uint8_t bad[kFrameHeaderBytes];
    std::memcpy(bad, b, sizeof b);
    bad[0] ^= 1;
    CHECK(!decode_frame_header(bad, sizeof bad, &r));
    CHECK(!decode_frame_header(b, 100, &r));

    CHECK(payload_size(kPixY8, 5, 3) == 15);
    CHECK(payload_size(kPixNv21, 5, 3) == 15 + 2 * 3 * 2);
    CHECK(payload_size(kPixRgb8, 2, 2) == 12);
    CHECK(payload_size(99, 2, 2) == 0);

    // A file with one RAW16 frame and one sensor event.
    const std::string path = dir + "/test_capture.mcap";
    CaptureWriter w;
    CHECK(w.open(path, "holoscope-test", "{\"model\":\"test\"}", "{\"mode\":\"photo\"}", 1000, {{"run_id", "t1"}}));
    std::vector<uint8_t> px(h.payload_bytes);
    for (size_t i = 0; i < px.size(); ++i) px[i] = static_cast<uint8_t>(i * 7);
    h = r;  // decoded (possibly corrupted) header
    CHECK(w.write_frame("0", h, px.data(), 2000));
    // payload_bytes must match the format/dimensions (CO-2): an inflated (or short, or unknown-format) claim is
    // refused instead of reading past the caller's buffer into the file.
    {
        FrameHeaderV1 bad = r;
        bad.payload_bytes = 10 * static_cast<uint32_t>(payload_size(kPixRaw16, 6, 4));
        CHECK(!w.write_frame("0", bad, px.data(), 2001));
        bad.payload_bytes = static_cast<uint32_t>(payload_size(kPixRaw16, 6, 4)) - 1;
        CHECK(!w.write_frame("0", bad, px.data(), 2001));
        bad.payload_bytes = static_cast<uint32_t>(payload_size(kPixRaw16, 6, 4));
        bad.pixel_format = 99;
        CHECK(!w.write_frame("0", bad, px.data(), 2001));
        CHECK(w.frames() == 1);  // the refusals wrote nothing
    }
    SensorEventV1 e;
    e.t_ns = 123;
    e.type = 4;
    e.v[0] = 0.5f;
    CHECK(w.write_sensor(e, 2001));
    CHECK(w.frames() == 1 && w.sensor_events() == 1);
    CHECK(w.close("{\"frames\":1}", 3000));

    std::FILE* f = std::fopen(path.c_str(), "rb");
    CHECK(f != nullptr);
    if (f) {
        std::vector<uint8_t> all;
        uint8_t buf[4096];
        size_t n;
        while ((n = std::fread(buf, 1, sizeof buf, f)) > 0) all.insert(all.end(), buf, buf + n);
        std::fclose(f);
        static const uint8_t magic[8] = {0x89, 'M', 'C', 'A', 'P', '0', '\r', '\n'};
        CHECK(all.size() > 16 && std::memcmp(all.data(), magic, 8) == 0);
        CHECK(std::memcmp(all.data() + all.size() - 8, magic, 8) == 0);
        const std::string s(all.begin(), all.end());
        CHECK(s.find("holoscope.FrameV1") != std::string::npos);
        CHECK(s.find("/camera/0/image") != std::string::npos);
        CHECK(s.find("/sensor/gyroscope") != std::string::npos);
    }
    return check::finish("test_capture");
}
