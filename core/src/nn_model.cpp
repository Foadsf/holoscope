// holoscope: NN model file, validation and the overflow proof. Format: docs/NN_FORMAT.md.
// SPDX-License-Identifier: Apache-2.0
#include <algorithm>
#include <cstdlib>
#include <cstring>
#include <string>

#include "holoscope/crc32.hpp"
#include "holoscope/nn.hpp"

namespace holoscope {
namespace nn {

namespace {

bool fail(std::string* err, const std::string& msg) {
    if (err) *err = msg;
    return false;
}

struct Reader {
    const uint8_t* p;
    size_t n, pos = 0;
    bool ok = true;
    bool need(size_t k) {
        if (!ok || n - pos < k) ok = false;
        return ok;
    }
    uint32_t u32() {
        if (!need(4)) return 0;
        const uint32_t v = static_cast<uint32_t>(p[pos]) | (static_cast<uint32_t>(p[pos + 1]) << 8) |
                           (static_cast<uint32_t>(p[pos + 2]) << 16) | (static_cast<uint32_t>(p[pos + 3]) << 24);
        pos += 4;
        return v;
    }
    int32_t i32() { return static_cast<int32_t>(u32()); }
    float f32() {
        const uint32_t v = u32();
        float f;
        std::memcpy(&f, &v, 4);
        return f;
    }
    void bytes(void* dst, size_t k) {
        if (!need(k)) return;
        std::memcpy(dst, p + pos, k);
        pos += k;
    }
    void align4() {
        const size_t pad = (4 - (pos & 3)) & 3;
        if (need(pad)) pos += pad;
    }
};

struct Writer {
    std::vector<uint8_t> b;
    void u32(uint32_t v) {
        for (int i = 0; i < 4; ++i) b.push_back(static_cast<uint8_t>(v >> (8 * i)));
    }
    void i32(int32_t v) { u32(static_cast<uint32_t>(v)); }
    void f32(float f) {
        uint32_t v;
        std::memcpy(&v, &f, 4);
        u32(v);
    }
    void bytes(const void* p, size_t k) {
        const uint8_t* q = static_cast<const uint8_t*>(p);
        b.insert(b.end(), q, q + k);
    }
    void align4() {
        while (b.size() & 3) b.push_back(0);
    }
};

}  // namespace

int Model::radius() const {
    std::vector<int> depth(static_cast<size_t>(std::max(num_slots, 1)), 0);
    for (const auto& l : layers) {
        if (l.src0 < 0 || l.src0 >= num_slots || l.dst < 0 || l.dst >= num_slots) return 0;
        int d = depth[static_cast<size_t>(l.src0)];
        if (l.type == LayerType::Add && l.src1 >= 0 && l.src1 < num_slots)
            d = std::max(d, depth[static_cast<size_t>(l.src1)]);
        if (l.type == LayerType::Conv) d += (l.k - 1) / 2;
        depth[static_cast<size_t>(l.dst)] = d;
    }
    return out_slot >= 0 && out_slot < num_slots ? depth[static_cast<size_t>(out_slot)] : 0;
}

long long Model::macs_per_pixel() const {
    long long s = 0;
    for (const auto& l : layers)
        if (l.type == LayerType::Conv) s += static_cast<long long>(l.cin) * l.cout * l.k * l.k;
    return s;
}

bool validate_model(const Model& m, std::string* err) {
    if (m.in_channels < 1 || m.in_channels > kMaxChannels || m.out_channels < 1 || m.out_channels > kMaxChannels)
        return fail(err, "channel count out of range");
    if (m.num_slots < 2 || m.num_slots > kMaxSlots || m.out_slot < 1 || m.out_slot >= m.num_slots)
        return fail(err, "slot count out of range");
    if (m.layers.empty()) return fail(err, "model has no layers");
    std::vector<int> ch(static_cast<size_t>(m.num_slots), 0);
    ch[0] = m.in_channels;
    for (size_t i = 0; i < m.layers.size(); ++i) {
        const Layer& l = m.layers[i];
        const std::string at = "layer " + std::to_string(i) + ": ";
        auto slot_ok = [&](int s) { return s >= 0 && s < m.num_slots; };
        if (!slot_ok(l.src0) || !slot_ok(l.dst)) return fail(err, at + "slot out of range");
        if (l.dst == 0) return fail(err, at + "slot 0 (the input) is read-only");
        if (ch[static_cast<size_t>(l.src0)] == 0) return fail(err, at + "reads an unwritten slot");
        if (l.type == LayerType::Conv) {
            if (l.k != 1 && l.k != 3) return fail(err, at + "kernel size must be 1 or 3");
            if (l.cin < 1 || l.cin > kMaxChannels || l.cout < 1 || l.cout > kMaxChannels)
                return fail(err, at + "channel count out of range");
            if (ch[static_cast<size_t>(l.src0)] != l.cin) return fail(err, at + "input channels do not match its slot");
            if (l.dst == l.src0) return fail(err, at + "a convolution cannot run in place");
            const size_t taps = static_cast<size_t>(l.cin) * l.k * l.k;
            if (l.w.size() != taps * l.cout || l.bias.size() != static_cast<size_t>(l.cout) ||
                l.mult.size() != static_cast<size_t>(l.cout) || l.shift.size() != static_cast<size_t>(l.cout))
                return fail(err, at + "parameter sizes do not match");
            for (int co = 0; co < l.cout; ++co) {
                if (l.mult[static_cast<size_t>(co)] < 0) return fail(err, at + "negative multiplier");
                const int s = l.shift[static_cast<size_t>(co)];
                if (s < 32 || s > 62) return fail(err, at + "shift out of [32, 62]");
                // Overflow proof: |acc| <= sum|w| * 32768 + |bias| must fit in int32 (int16 inputs reach -32768).
                long long l1 = 0;
                for (size_t t = 0; t < taps; ++t) l1 += std::abs(static_cast<int>(l.w[static_cast<size_t>(co) * taps + t]));
                const long long bound = l1 * 32768LL + std::llabs(static_cast<long long>(l.bias[static_cast<size_t>(co)]));
                if (bound > 2147483647LL) return fail(err, at + "accumulator can overflow int32");
                // |acc * mult| < 2^62 and the rounding term 2^61 keep the 64-bit sum below 2^63.
            }
            ch[static_cast<size_t>(l.dst)] = l.cout;
        } else if (l.type == LayerType::Add) {
            if (!slot_ok(l.src1)) return fail(err, at + "slot out of range");
            const int c = ch[static_cast<size_t>(l.src0)];
            if (ch[static_cast<size_t>(l.src1)] != c || l.cin != c || l.cout != c)
                return fail(err, at + "add inputs must have equal channel counts");
            // a range test, not std::abs: |INT32_MIN| is undefined and slipped through (issue #79)
            if (l.m0 < -16384 || l.m0 > 16384 || l.m1 < -16384 || l.m1 > 16384)
                return fail(err, at + "add multiplier out of range");
            if (l.add_shift < 0 || l.add_shift > 30) return fail(err, at + "add shift out of [0, 30]");
            ch[static_cast<size_t>(l.dst)] = c;
        } else {
            return fail(err, at + "unknown layer type");
        }
    }
    if (ch[static_cast<size_t>(m.out_slot)] != m.out_channels)
        return fail(err, "output slot does not hold out_channels channels");
    return true;
}

bool parse_model(const uint8_t* data, size_t n, Model* out, std::string* err) {
    try {
        if (!data || !out) return fail(err, "invalid arguments");
        if (n < 40 || std::memcmp(data, "HSNN", 4) != 0) return fail(err, "not an HSNN model");
        uint32_t stored;
        std::memcpy(&stored, data + n - 4, 4);  // little-endian hosts only (all supported targets)
        if (crc32_update(0, data, n - 4) != stored) return fail(err, "CRC mismatch");
        Reader r{data, n - 4};
        r.pos = 4;
        Model m;
        if (r.u32() != kFormatVersion) return fail(err, "unsupported model version");
        m.in_channels = r.i32();
        m.out_channels = r.i32();
        m.num_slots = r.i32();
        m.out_slot = r.i32();
        m.in_scale = r.f32();
        m.out_scale = r.f32();
        const uint32_t nl = r.u32();
        if (!r.ok || nl == 0 || nl > 256) return fail(err, "bad header");
        for (uint32_t i = 0; i < nl && r.ok; ++i) {
            Layer l;
            l.type = static_cast<LayerType>(r.u32());
            if (l.type == LayerType::Conv) {
                l.src0 = r.i32();
                l.dst = r.i32();
                l.cin = r.i32();
                l.cout = r.i32();
                l.k = r.i32();
                l.relu = r.u32() != 0;
                if (!r.ok || l.cin < 1 || l.cin > kMaxChannels || l.cout < 1 || l.cout > kMaxChannels ||
                    (l.k != 1 && l.k != 3))
                    return fail(err, "bad conv layer header");
                l.w.resize(static_cast<size_t>(l.cout) * l.cin * l.k * l.k);
                r.bytes(l.w.data(), l.w.size());
                r.align4();
                l.bias.resize(static_cast<size_t>(l.cout));
                l.mult.resize(static_cast<size_t>(l.cout));
                l.shift.resize(static_cast<size_t>(l.cout));
                for (auto& v : l.bias) v = r.i32();
                for (auto& v : l.mult) v = r.i32();
                r.bytes(l.shift.data(), l.shift.size());
                r.align4();
            } else if (l.type == LayerType::Add) {
                l.src0 = r.i32();
                l.src1 = r.i32();
                l.dst = r.i32();
                l.cin = l.cout = r.i32();
                l.k = 1;
                l.m0 = r.i32();
                l.m1 = r.i32();
                l.add_shift = r.i32();
            } else {
                return fail(err, "unknown layer type");
            }
            m.layers.push_back(std::move(l));
        }
        if (!r.ok) return fail(err, "truncated model");
        if (r.pos != r.n) return fail(err, "trailing bytes in model");
        if (!validate_model(m, err)) return false;
        *out = std::move(m);
        return true;
    } catch (...) {
        return fail(err, "exception while parsing the model");
    }
}

std::vector<uint8_t> serialize_model(const Model& m) {
    Writer w;
    w.bytes("HSNN", 4);
    w.u32(kFormatVersion);
    w.i32(m.in_channels);
    w.i32(m.out_channels);
    w.i32(m.num_slots);
    w.i32(m.out_slot);
    w.f32(m.in_scale);
    w.f32(m.out_scale);
    w.u32(static_cast<uint32_t>(m.layers.size()));
    for (const auto& l : m.layers) {
        w.u32(static_cast<uint32_t>(l.type));
        if (l.type == LayerType::Conv) {
            w.i32(l.src0);
            w.i32(l.dst);
            w.i32(l.cin);
            w.i32(l.cout);
            w.i32(l.k);
            w.u32(l.relu ? 1u : 0u);
            w.bytes(l.w.data(), l.w.size());
            w.align4();
            for (auto v : l.bias) w.i32(v);
            for (auto v : l.mult) w.i32(v);
            w.bytes(l.shift.data(), l.shift.size());
            w.align4();
        } else {
            w.i32(l.src0);
            w.i32(l.src1);
            w.i32(l.dst);
            w.i32(l.cin);
            w.i32(l.m0);
            w.i32(l.m1);
            w.i32(l.add_shift);
        }
    }
    w.u32(crc32_update(0, w.b.data(), w.b.size()));
    return w.b;
}

std::vector<Tile> make_tiles(int w, int h, int tile, int halo) {
    std::vector<Tile> t;
    if (w <= 0 || h <= 0) return t;
    if (tile <= 0) tile = 256;
    for (int y0 = 0; y0 < h; y0 += tile)
        for (int x0 = 0; x0 < w; x0 += tile) {
            Tile a;
            a.x0 = x0;
            a.y0 = y0;
            a.x1 = std::min(w, x0 + tile);
            a.y1 = std::min(h, y0 + tile);
            a.ex0 = std::max(0, a.x0 - halo);
            a.ey0 = std::max(0, a.y0 - halo);
            a.ex1 = std::min(w, a.x1 + halo);
            a.ey1 = std::min(h, a.y1 + halo);
            t.push_back(a);
        }
    return t;
}

}  // namespace nn
}  // namespace holoscope
