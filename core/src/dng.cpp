// SPDX-License-Identifier: Apache-2.0
#include "holoscope/dng.hpp"

#include <algorithm>
#include <cmath>
#include <cstdio>
#include <cstring>
#include <utility>
#include <vector>

#include "holoscope/parallel.hpp"

namespace holoscope {
namespace {

enum : uint16_t { BYTE = 1, ASCII = 2, SHORT = 3, LONG = 4, RATIONAL = 5, SRATIONAL = 10 };

struct Entry {
    uint16_t tag, type;
    uint32_t count;
    std::string data;  // little-endian payload
};

void put16(std::string& s, uint16_t v) {
    s.push_back(static_cast<char>(v & 0xFF));
    s.push_back(static_cast<char>(v >> 8));
}
void put32(std::string& s, uint32_t v) {
    for (int i = 0; i < 4; ++i) s.push_back(static_cast<char>((v >> (8 * i)) & 0xFF));
}

// floor(v * den + 1/2): the rounding python/holoscope/dngio.py uses too.
int64_t rnd(double v, double den) { return static_cast<int64_t>(std::floor(v * den + 0.5)); }

Entry shorts(uint16_t tag, std::initializer_list<uint16_t> v) {
    Entry e{tag, SHORT, static_cast<uint32_t>(v.size()), {}};
    for (uint16_t x : v) put16(e.data, x);
    return e;
}
Entry longs(uint16_t tag, std::initializer_list<uint32_t> v) {
    Entry e{tag, LONG, static_cast<uint32_t>(v.size()), {}};
    for (uint32_t x : v) put32(e.data, x);
    return e;
}
Entry bytes(uint16_t tag, std::initializer_list<uint8_t> v) {
    Entry e{tag, BYTE, static_cast<uint32_t>(v.size()), {}};
    for (uint8_t x : v) e.data.push_back(static_cast<char>(x));
    return e;
}
Entry ascii(uint16_t tag, const std::string& s) {
    Entry e{tag, ASCII, static_cast<uint32_t>(s.size() + 1), s};
    e.data.push_back('\0');
    return e;
}
Entry rationals(uint16_t tag, const double* v, int n, double den) {
    Entry e{tag, RATIONAL, static_cast<uint32_t>(n), {}};
    for (int i = 0; i < n; ++i) {
        const int64_t num = std::max<int64_t>(0, rnd(v[i], den));
        put32(e.data, static_cast<uint32_t>(std::min<int64_t>(num, 0xFFFFFFFFLL)));
        put32(e.data, static_cast<uint32_t>(den));
    }
    return e;
}
Entry srationals(uint16_t tag, const double* v, int n, double den) {
    Entry e{tag, SRATIONAL, static_cast<uint32_t>(n), {}};
    for (int i = 0; i < n; ++i) {
        const int64_t num = std::max<int64_t>(INT32_MIN, std::min<int64_t>(INT32_MAX, rnd(v[i], den)));
        put32(e.data, static_cast<uint32_t>(static_cast<int32_t>(num)));
        put32(e.data, static_cast<uint32_t>(static_cast<int32_t>(den)));
    }
    return e;
}

}  // namespace

std::string dng_bytes(const uint16_t* rows, int width, int height, size_t row_stride, const DngMeta& m) {
    // DNG CFAPattern colours: 0 red, 1 green, 2 blue.
    static const uint8_t kCfa[4][4] = {{0, 1, 1, 2}, {1, 0, 2, 1}, {1, 2, 0, 1}, {2, 1, 1, 0}};
    const uint8_t* cfa = kCfa[std::min(3, std::max(0, m.cfa))];
    const uint32_t image_bytes = static_cast<uint32_t>(width) * static_cast<uint32_t>(height) * 2u;

    std::vector<Entry> e;
    e.push_back(longs(254, {0}));
    e.push_back(longs(256, {static_cast<uint32_t>(width)}));
    e.push_back(longs(257, {static_cast<uint32_t>(height)}));
    e.push_back(shorts(258, {16}));
    e.push_back(shorts(259, {1}));
    e.push_back(shorts(262, {32803}));
    if (!m.description.empty()) e.push_back(ascii(270, m.description));
    e.push_back(ascii(271, m.make));
    e.push_back(ascii(272, m.model));
    e.push_back(longs(273, {0}));  // strip offset, patched below
    e.push_back(shorts(274, {static_cast<uint16_t>(m.orientation)}));
    e.push_back(shorts(277, {1}));
    e.push_back(longs(278, {static_cast<uint32_t>(height)}));
    e.push_back(longs(279, {image_bytes}));
    e.push_back(shorts(284, {1}));
    e.push_back(ascii(305, m.software));
    e.push_back(shorts(33421, {2, 2}));
    e.push_back(bytes(33422, {cfa[0], cfa[1], cfa[2], cfa[3]}));
    e.push_back(rationals(33434, &m.exposure_s, 1, 1000000.0));  // microseconds
    e.push_back(rationals(33437, &m.f_number, 1, 1000.0));
    e.push_back(shorts(34855, {static_cast<uint16_t>(std::max(0, std::min(65535, m.iso)))}));
    e.push_back(rationals(37386, &m.focal_length_mm, 1, 1000.0));
    e.push_back(bytes(50706, {1, 4, 0, 0}));
    e.push_back(bytes(50707, {1, 1, 0, 0}));
    e.push_back(ascii(50708, m.unique_model.empty() ? m.model : m.unique_model));
    e.push_back(shorts(50713, {2, 2}));
    e.push_back(rationals(50714, m.black_level, 4, 1000.0));
    e.push_back(longs(50717, {static_cast<uint32_t>(m.white_level)}));
    e.push_back(srationals(50721, m.color_matrix1, 9, 10000.0));
    if (m.illuminant2) e.push_back(srationals(50722, m.color_matrix2, 9, 10000.0));
    e.push_back(srationals(50723, m.camera_calibration1, 9, 10000.0));
    if (m.illuminant2) e.push_back(srationals(50724, m.camera_calibration2, 9, 10000.0));
    e.push_back(rationals(50728, m.as_shot_neutral, 3, 1000000.0));
    e.push_back(shorts(50778, {static_cast<uint16_t>(m.illuminant1)}));
    if (m.illuminant2) e.push_back(shorts(50779, {static_cast<uint16_t>(m.illuminant2)}));
    if (m.has_forward) {
        e.push_back(srationals(50964, m.forward_matrix1, 9, 10000.0));
        if (m.illuminant2) e.push_back(srationals(50965, m.forward_matrix2, 9, 10000.0));
    }
    // tags were added in ascending order, as TIFF requires

    const uint32_t ifd_off = 8;
    const uint32_t ifd_size = 2 + 12 * static_cast<uint32_t>(e.size()) + 4;
    uint32_t extra_off = ifd_off + ifd_size;
    std::string extra;
    for (const Entry& x : e)
        if (x.data.size() > 4) extra.append(x.data.size() % 2 ? x.data + '\0' : x.data);
    uint32_t strip_off = extra_off + static_cast<uint32_t>(extra.size());
    strip_off = (strip_off + 15u) & ~15u;  // 16-byte aligned image data

    std::string out;
    out.reserve(strip_off + image_bytes);
    out.append("II*\0", 4);
    put32(out, ifd_off);
    put16(out, static_cast<uint16_t>(e.size()));
    uint32_t cursor = extra_off;
    for (Entry& x : e) {
        if (x.tag == 273) {
            x.data.clear();
            put32(x.data, strip_off);
        }
        put16(out, x.tag);
        put16(out, x.type);
        put32(out, x.count);
        if (x.data.size() <= 4) {
            std::string v = x.data;
            v.resize(4, '\0');
            out.append(v);
        } else {
            put32(out, cursor);
            cursor += static_cast<uint32_t>(x.data.size() + x.data.size() % 2);
        }
    }
    put32(out, 0);  // no next IFD
    out.append(extra);
    out.resize(strip_off, '\0');
    const size_t row_bytes = static_cast<size_t>(width) * 2;
    out.resize(strip_off + static_cast<size_t>(height) * row_bytes);
    const unsigned char* src = reinterpret_cast<const unsigned char*>(rows);
    const uint16_t probe = 1;
    unsigned char lo;
    std::memcpy(&lo, &probe, 1);
    for (int y = 0; y < height; ++y) {
        // One bulk copy per row: camera RAW buffers may be mapped uncached, where 2-byte reads are slow.
        char* dst = &out[strip_off + static_cast<size_t>(y) * row_bytes];
        std::memcpy(dst, src + static_cast<size_t>(y) * row_stride, row_bytes);
        if (lo != 1)  // big-endian host: samples are little-endian in the file
            for (size_t i = 0; i < row_bytes; i += 2) std::swap(dst[i], dst[i + 1]);
    }
    return out;
}

bool write_dng(const char* path, const uint16_t* rows, int width, int height, size_t row_stride, const DngMeta& m) {
    if (!path || !rows || width <= 0 || height <= 0 || row_stride < static_cast<size_t>(width) * 2) return false;
    const std::string b = dng_bytes(rows, width, height, row_stride, m);
    std::FILE* f = std::fopen(path, "wb");
    if (!f) return false;
    const bool ok = std::fwrite(b.data(), 1, b.size(), f) == b.size();
    return std::fclose(f) == 0 && ok;
}

bool raw_merge(const uint16_t* const* frames, const size_t* strides, int n, int width, int height, int shift,
               uint16_t* out, int threads) {
    if (!frames || !strides || !out || n <= 0 || width <= 0 || height <= 0 || shift < 0 || shift > 6) return false;
    const uint64_t half = static_cast<uint64_t>(n) / 2;
    parallel_rows(height, 64, threads, [&](int y0, int y1) {
        std::vector<uint64_t> acc(static_cast<size_t>(width));
        std::vector<uint16_t> row(static_cast<size_t>(width));
        for (int y = y0; y < y1; ++y) {
            std::fill(acc.begin(), acc.end(), 0);
            for (int i = 0; i < n; ++i) {
                // bulk row copy: frames may live in uncached camera buffers
                std::memcpy(row.data(), reinterpret_cast<const unsigned char*>(frames[i]) + y * strides[i],
                            2 * static_cast<size_t>(width));
                for (int x = 0; x < width; ++x) acc[x] += row[x];
            }
            uint16_t* o = out + static_cast<size_t>(y) * width;
            for (int x = 0; x < width; ++x)
                o[x] = static_cast<uint16_t>(std::min<uint64_t>(((acc[x] << shift) + half) / n, 65535));
        }
    });
    return true;
}

}  // namespace holoscope
