// SPDX-License-Identifier: Apache-2.0
// DNG writer and RAW merge. The DNG is parsed back as TIFF: sorted tags, values where the tags say, the strip equal
// to the input. The merge is exact and identical for 1, 2, 4 and 8 threads. --corrupt (negative control) flips one
// sample of the parsed strip, which must fail the round trip.
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <map>
#include <string>
#include <vector>

#include "check.hpp"
#include "holoscope/dng.hpp"

namespace {

uint16_t rd16(const std::string& b, size_t o) {
    return static_cast<uint16_t>(static_cast<unsigned char>(b[o]) | (static_cast<unsigned char>(b[o + 1]) << 8));
}
uint32_t rd32(const std::string& b, size_t o) { return rd16(b, o) | (static_cast<uint32_t>(rd16(b, o + 2)) << 16); }

struct Tag {
    uint16_t type;
    uint32_t count, value;  // value or offset
};

}  // namespace

int main(int argc, char** argv) {
    const bool corrupt = check::has_flag(argc, argv, "--corrupt");
    const int w = 64, h = 48;
    const size_t stride = 2 * w + 16;  // padded rows, as Android RAW_SENSOR images may have
    std::vector<unsigned char> buf(stride * h, 0xEE);
    for (int y = 0; y < h; ++y)
        for (int x = 0; x < w; ++x) {
            const uint16_t v = static_cast<uint16_t>((x * 13 + y * 7) % 1024);
            std::memcpy(&buf[y * stride + 2 * x], &v, 2);
        }
    holoscope::DngMeta m;
    m.cfa = 1;
    m.white_level = 1023;
    m.black_level[0] = m.black_level[1] = m.black_level[2] = m.black_level[3] = 64.0;
    m.as_shot_neutral[0] = 0.5;
    m.as_shot_neutral[2] = 0.6;
    m.illuminant1 = 21;
    m.illuminant2 = 17;
    m.orientation = 6;
    m.exposure_s = 0.02;
    m.f_number = 1.7;
    m.focal_length_mm = 4.3;
    m.iso = 160;
    m.make = "samsung";
    m.model = "SM-N950F";
    m.software = "holoscope test";
    m.description = "{\"schema\":\"holoscope.image/1\"}";
    const std::string b = holoscope::dng_bytes(reinterpret_cast<const uint16_t*>(buf.data()), w, h, stride, m);

    CHECK(b.compare(0, 4, std::string("II*\0", 4)) == 0);
    const uint32_t ifd = rd32(b, 4);
    const uint16_t n = rd16(b, ifd);
    std::map<uint16_t, Tag> tags;
    uint16_t prev = 0;
    for (uint16_t i = 0; i < n; ++i) {
        const size_t o = ifd + 2 + 12u * i;
        const uint16_t tag = rd16(b, o);
        CHECK(tag > prev);  // ascending
        prev = tag;
        tags[tag] = {rd16(b, o + 2), rd32(b, o + 4), rd32(b, o + 8)};
    }
    CHECK(tags.count(256) && tags[256].value == static_cast<uint32_t>(w));
    CHECK(tags.count(257) && tags[257].value == static_cast<uint32_t>(h));
    CHECK(tags.count(262) && (tags[262].value & 0xFFFF) == 32803);
    CHECK(tags.count(274) && (tags[274].value & 0xFFFF) == 6);
    CHECK(tags.count(33422) && tags[33422].value == (1u | (0u << 8) | (2u << 16) | (1u << 24)));  // GRBG
    CHECK(tags.count(50717) && tags[50717].value == 1023u);
    CHECK(tags.count(50722) && tags.count(50779));  // dual illuminant
    CHECK(tags.count(50714) && tags[50714].count == 4);
    const uint32_t bl = tags[50714].value;
    CHECK(rd32(b, bl) == 64000u && rd32(b, bl + 4) == 1000u);
    const uint32_t strip = tags[273].value, nbytes = tags[279].value;
    CHECK(strip % 16 == 0 && nbytes == static_cast<uint32_t>(w * h * 2) && b.size() == strip + nbytes);
    std::string img = b.substr(strip, nbytes);
    if (corrupt) img[2 * (10 * w + 5)] ^= 0x01;
    int bad = 0;
    for (int y = 0; y < h; ++y)
        for (int x = 0; x < w; ++x) {
            uint16_t v;
            std::memcpy(&v, &buf[y * stride + 2 * x], 2);
            if (rd16(img, 2 * (static_cast<size_t>(y) * w + x)) != v) ++bad;
        }
    CHECK(bad == 0);
    std::string desc = b.substr(tags[270].value, tags[270].count - 1);
    CHECK(desc == m.description);

    // merge: 5 frames, exact integer mean scaled by 16, same for every thread count
    std::vector<std::vector<uint16_t>> fr(5, std::vector<uint16_t>(w * h));
    for (int i = 0; i < 5; ++i)
        for (int k = 0; k < w * h; ++k) fr[i][k] = static_cast<uint16_t>((k * 31 + i * 101) % 1024);
    const uint16_t* ptrs[5];
    size_t strides[5];
    for (int i = 0; i < 5; ++i) {
        ptrs[i] = fr[i].data();
        strides[i] = 2 * w;
    }
    std::vector<uint16_t> ref(w * h);
    CHECK(holoscope::raw_merge(ptrs, strides, 5, w, h, 4, ref.data(), 1));
    for (int k = 0; k < w * h; ++k) {
        uint64_t s = 0;
        for (int i = 0; i < 5; ++i) s += fr[i][k];
        if (ref[k] != static_cast<uint16_t>(((s << 4) + 2) / 5)) {
            ++check::failures();
            break;
        }
    }
    for (int t : {2, 4, 8}) {
        std::vector<uint16_t> o(w * h);
        CHECK(holoscope::raw_merge(ptrs, strides, 5, w, h, 4, o.data(), t));
        CHECK(o == ref);
    }
    return check::finish("test_dng");
}
