// holoscope: DNG writer (see dng.hpp). Layout, fixed so that python/holoscope/dng.py can match it byte for byte:
// "II*\0", IFD0 at offset 8 with the tags in ascending order, then every value longer than 4 bytes in tag order (each
// padded to an even length), then the single strip of little-endian 16-bit samples.
// SPDX-License-Identifier: Apache-2.0
#include "holoscope/dng.hpp"

#include <cmath>
#include <cstdio>
#include <cstring>

namespace holoscope {

int cfa_color(int cfa, int row, int col) {
    static const int kPat[4][4] = {{0, 1, 1, 2}, {1, 0, 2, 1}, {1, 2, 0, 1}, {2, 1, 1, 0}};
    if (cfa < 0 || cfa > 3) return -1;
    return kPat[cfa][((row & 1) << 1) | (col & 1)];
}

namespace {

enum : uint16_t { BYTE = 1, ASCII = 2, SHORT = 3, LONG = 4, RATIONAL = 5, SRATIONAL = 10, DOUBLE = 12 };

struct Entry {
    uint16_t tag, type;
    uint32_t count;
    std::vector<uint8_t> data;
};

void put16(std::vector<uint8_t>& v, uint32_t x) {
    v.push_back(static_cast<uint8_t>(x));
    v.push_back(static_cast<uint8_t>(x >> 8));
}
void put32(std::vector<uint8_t>& v, uint32_t x) {
    for (int i = 0; i < 4; ++i) v.push_back(static_cast<uint8_t>(x >> (8 * i)));
}

// Round half away from zero (std::llround), clamped to the type's range.
int64_t rnd(double x) { return std::llround(x); }

struct Ifd {
    std::vector<Entry> e;
    void add(uint16_t tag, uint16_t type, uint32_t count, std::vector<uint8_t> d) {
        e.push_back({tag, type, count, std::move(d)});
    }
    void shorts(uint16_t tag, std::initializer_list<uint32_t> v) {
        std::vector<uint8_t> d;
        for (uint32_t x : v) put16(d, x);
        add(tag, SHORT, static_cast<uint32_t>(v.size()), d);
    }
    void longs(uint16_t tag, std::initializer_list<uint32_t> v) {
        std::vector<uint8_t> d;
        for (uint32_t x : v) put32(d, x);
        add(tag, LONG, static_cast<uint32_t>(v.size()), d);
    }
    void bytes(uint16_t tag, std::initializer_list<uint8_t> v) { add(tag, BYTE, static_cast<uint32_t>(v.size()), v); }
    void ascii(uint16_t tag, const std::string& s) {
        std::vector<uint8_t> d(s.begin(), s.end());
        d.push_back(0);
        add(tag, ASCII, static_cast<uint32_t>(d.size()), d);
    }
    void rationals(uint16_t tag, const double* v, int n, double den) {
        std::vector<uint8_t> d;
        for (int i = 0; i < n; ++i) {
            int64_t num = rnd(v[i] * den);
            if (num < 0) num = 0;
            if (num > 0xFFFFFFFFLL) num = 0xFFFFFFFFLL;
            put32(d, static_cast<uint32_t>(num));
            put32(d, static_cast<uint32_t>(den));
        }
        add(tag, RATIONAL, static_cast<uint32_t>(n), d);
    }
    void srationals(uint16_t tag, const double* v, int n, double den) {
        std::vector<uint8_t> d;
        for (int i = 0; i < n; ++i) {
            int64_t num = rnd(v[i] * den);
            if (num < INT32_MIN) num = INT32_MIN;
            if (num > INT32_MAX) num = INT32_MAX;
            put32(d, static_cast<uint32_t>(static_cast<int32_t>(num)));
            put32(d, static_cast<uint32_t>(static_cast<int32_t>(den)));
        }
        add(tag, SRATIONAL, static_cast<uint32_t>(n), d);
    }
    void doubles(uint16_t tag, const double* v, int n) {
        std::vector<uint8_t> d(static_cast<size_t>(8 * n));
        for (int i = 0; i < n; ++i) {
            uint64_t bits;
            std::memcpy(&bits, &v[i], 8);
            for (int k = 0; k < 8; ++k) d[static_cast<size_t>(8 * i + k)] = static_cast<uint8_t>(bits >> (8 * k));
        }
        add(tag, DOUBLE, static_cast<uint32_t>(n), d);
    }
};

const double kMatDen = 1048576.0;  // 2^20: Camera2 matrices are multiples of 1/1024 or 1/10000-ish; exact for 1/1024

}  // namespace

bool dng_encode(const uint16_t* pixels, int stride, const DngMeta& m, std::vector<uint8_t>& out) {
    if (!pixels || m.width <= 0 || m.height <= 0 || stride < m.width || m.width > 65535 || m.height > 65535) return false;
    if (cfa_color(m.cfa, 0, 0) < 0) return false;
    // The strip is one run of 2-byte samples: its byte count must fit the 32-bit TIFF tag, and w,h <= 65535
    // allow a strip past 2^32 (CO-7). Compute it in 64 bits and refuse the oversized image outright.
    const uint64_t strip_bytes64 = static_cast<uint64_t>(m.width) * static_cast<uint64_t>(m.height) * 2u;
    if (strip_bytes64 > 0xFFFFFFFFull) return false;
    const uint32_t strip_bytes = static_cast<uint32_t>(strip_bytes64);
    // Black/white go through std::llround, which is UB for non-finite values; they are 16-bit sample levels, so
    // bound them to that range as well (CO-7).
    for (int i = 0; i < 4; ++i)
        if (!std::isfinite(m.black[i]) || m.black[i] < -65535.0 || m.black[i] > 65535.0) return false;
    if (!std::isfinite(m.white) || m.white <= 0.0 || m.white > 65535.0) return false;
    uint8_t pat[4];
    for (int i = 0; i < 4; ++i) pat[i] = static_cast<uint8_t>(cfa_color(m.cfa, i >> 1, i & 1));

    Ifd f;
    f.longs(254, {0});
    f.longs(256, {static_cast<uint32_t>(m.width)});
    f.longs(257, {static_cast<uint32_t>(m.height)});
    f.shorts(258, {16});
    f.shorts(259, {1});
    f.shorts(262, {32803});
    if (!m.description.empty()) f.ascii(270, m.description);
    f.ascii(271, m.make.empty() ? "unknown" : m.make);
    f.ascii(272, m.model.empty() ? "unknown" : m.model);
    f.longs(273, {0});  // patched below
    f.shorts(274, {static_cast<uint32_t>(m.orientation >= 1 && m.orientation <= 8 ? m.orientation : 1)});
    f.shorts(277, {1});
    f.longs(278, {static_cast<uint32_t>(m.height)});
    f.longs(279, {strip_bytes});
    f.shorts(284, {1});
    if (!m.software.empty()) f.ascii(305, m.software);
    if (!m.datetime.empty()) f.ascii(306, m.datetime);
    f.shorts(33421, {2, 2});
    f.bytes(33422, {pat[0], pat[1], pat[2], pat[3]});
    if (m.exposure_s > 0) f.rationals(33434, &m.exposure_s, 1, m.exposure_s < 4.0 ? 1e9 : 1e3);
    if (m.fnumber > 0) f.rationals(33437, &m.fnumber, 1, 1000.0);
    if (m.iso > 0) f.shorts(34855, {static_cast<uint32_t>(m.iso > 65535 ? 65535 : m.iso)});
    if (m.focal_mm > 0) f.rationals(37386, &m.focal_mm, 1, 1000.0);
    f.bytes(50706, {1, 4, 0, 0});
    f.bytes(50707, {1, 1, 0, 0});
    f.ascii(50708, m.unique_model.empty() ? (m.model.empty() ? "unknown" : m.model) : m.unique_model);
    f.bytes(50710, {0, 1, 2});
    f.shorts(50711, {1});
    f.shorts(50713, {2, 2});
    f.rationals(50714, m.black, 4, 256.0);
    f.longs(50717, {static_cast<uint32_t>(rnd(m.white))});
    f.srationals(50721, m.color_matrix1, 9, kMatDen);
    if (m.has_matrix2) f.srationals(50722, m.color_matrix2, 9, kMatDen);
    f.srationals(50723, m.calibration1, 9, kMatDen);
    if (m.has_matrix2) f.srationals(50724, m.calibration2, 9, kMatDen);
    f.rationals(50728, m.as_shot_neutral, 3, kMatDen);
    f.srationals(50730, &m.baseline_exposure, 1, 1000.0);
    f.shorts(50778, {static_cast<uint32_t>(m.illuminant1)});
    if (m.has_matrix2) f.shorts(50779, {static_cast<uint32_t>(m.illuminant2)});
    if (m.has_forward) {
        f.srationals(50964, m.forward_matrix1, 9, kMatDen);
        if (m.has_matrix2) f.srationals(50965, m.forward_matrix2, 9, kMatDen);
    }
    if (m.noise_n == 3) f.doubles(51041, m.noise_profile, 6);

    // Entries are added in ascending tag order above; the layout below relies on it.
    const uint32_t n = static_cast<uint32_t>(f.e.size());
    uint32_t data_off = 8 + 2 + 12 * n + 4;
    std::vector<uint32_t> offs(n, 0);
    for (uint32_t i = 0; i < n; ++i) {
        if (f.e[i].data.size() > 4) {
            offs[i] = data_off;
            data_off += static_cast<uint32_t>((f.e[i].data.size() + 1) & ~size_t(1));
        }
    }
    const uint32_t strip_off = data_off;
    for (auto& e : f.e)
        if (e.tag == 273) e.data = {static_cast<uint8_t>(strip_off), static_cast<uint8_t>(strip_off >> 8),
                                    static_cast<uint8_t>(strip_off >> 16), static_cast<uint8_t>(strip_off >> 24)};

    out.clear();
    out.reserve(static_cast<size_t>(strip_off) + strip_bytes);
    out.insert(out.end(), {'I', 'I', 42, 0});
    put32(out, 8);
    put16(out, n);
    for (uint32_t i = 0; i < n; ++i) {
        const Entry& e = f.e[i];
        put16(out, e.tag);
        put16(out, e.type);
        put32(out, e.count);
        if (e.data.size() > 4) {
            put32(out, offs[i]);
        } else {
            uint8_t v[4] = {0, 0, 0, 0};
            std::memcpy(v, e.data.data(), e.data.size());
            out.insert(out.end(), v, v + 4);
        }
    }
    put32(out, 0);
    for (uint32_t i = 0; i < n; ++i) {
        const Entry& e = f.e[i];
        if (e.data.size() <= 4) continue;
        out.insert(out.end(), e.data.begin(), e.data.end());
        if (e.data.size() & 1) out.push_back(0);
    }
    for (int y = 0; y < m.height; ++y) {
        const uint16_t* row = pixels + static_cast<size_t>(y) * static_cast<size_t>(stride);
        for (int x = 0; x < m.width; ++x) put16(out, row[x]);
    }
    return true;
}

bool dng_write(const char* path, const uint16_t* pixels, int stride, const DngMeta& m) {
    if (!path) return false;
    std::vector<uint8_t> buf;
    if (!dng_encode(pixels, stride, m, buf)) return false;
    FILE* fp = std::fopen(path, "wb");
    if (!fp) return false;
    const bool ok = std::fwrite(buf.data(), 1, buf.size(), fp) == buf.size();
    return std::fclose(fp) == 0 && ok;
}

}  // namespace holoscope
