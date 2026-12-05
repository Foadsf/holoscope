// holoscope: seeded synthetic RAW bursts for the merge tests and benchmark. A textured scene (value noise, a grid of
// edges and a bright patch near white), each frame shifted by whole quads plus one moving square, with noise drawn
// from a noise model (shot + read, DN). Deterministic for a seed on every platform (integer generator, no libm in the
// sample path beyond sqrt and log on doubles of fixed inputs).
// SPDX-License-Identifier: Apache-2.0
#pragma once

#include <cmath>
#include <cstdint>
#include <vector>

#include "holoscope/raw_merge.hpp"

namespace rawtest {

struct Burst {
    int w = 0, h = 0, white = 1023;
    float black = 64;
    std::vector<std::vector<uint16_t>> data;
    std::vector<int> iso;
    std::vector<double> exposure_s;
    std::vector<holoscope::RawFrame> frames() const {
        std::vector<holoscope::RawFrame> f(data.size());
        for (size_t i = 0; i < data.size(); ++i) {
            f[i].data = data[i].data();
            f[i].stride = w;
            for (float& b : f[i].black) b = black;
            f[i].exposure_s = exposure_s[i];
            f[i].iso = iso[i];
        }
        return f;
    }
};

struct Rng {
    uint64_t s;
    explicit Rng(uint64_t seed) : s(seed * 0x9E3779B97F4A7C15ull + 1) {}
    uint64_t next() {
        s ^= s << 13;
        s ^= s >> 7;
        s ^= s << 17;
        return s;
    }
    double uni() { return (static_cast<double>(next() >> 11) + 0.5) / 9007199254740992.0; }
    double gauss() { return std::sqrt(-2.0 * std::log(uni())) * std::cos(6.283185307179586 * uni()); }
};

// Scene radiance in DN above black at the reference exposure, at raw position (x, y).
inline double scene(int x, int y, int w, int h) {
    const double u = static_cast<double>(x) / w, v = static_cast<double>(y) / h;
    double s = 180 + 120 * std::sin(13 * u + 2 * v) * std::cos(9 * v - 3 * u) + 60 * std::sin(71 * u * v);
    if (((x / 48) + (y / 48)) % 2 == 0) s += 140;                        // grid of edges
    if (u > 0.7 && u < 0.8 && v > 0.15 && v < 0.3) s = 1100;              // clipped patch
    return s;
}

// n frames of w x h; frame i shifted by (sx[i], sy[i]) quads; ev[i] (stops) scales the exposure. moving: a 64 x 64
// raw-pixel square that moves 6 px per frame (robustness must reject it).
inline Burst make_burst(int w, int h, int n, uint64_t seed, const holoscope::NoiseModel& nm, int iso = 100,
                        const std::vector<double>& ev = {}, bool moving = true, int max_shift = 3) {
    Burst b;
    b.w = w;
    b.h = h;
    Rng r(seed);
    for (int i = 0; i < n; ++i) {
        const int sx = i == 0 ? 0 : static_cast<int>(r.next() % (2 * max_shift + 1)) - max_shift;
        const int sy = i == 0 ? 0 : static_cast<int>(r.next() % (2 * max_shift + 1)) - max_shift;
        const double g = ev.empty() ? 1.0 : std::pow(2.0, ev[static_cast<size_t>(i) % ev.size()]);
        std::vector<uint16_t> d(static_cast<size_t>(w) * h);
        const double shot = nm.shot(iso), read = nm.read(iso);
        for (int y = 0; y < h; ++y)
            for (int x = 0; x < w; ++x) {
                double s = scene(x + 2 * sx, y + 2 * sy, w, h) * g;
                const int mx = w / 3 + 6 * i, my = h / 2;
                if (moving && x >= mx && x < mx + 64 && y >= my && y < my + 64) s = 30 * g;
                const double sd = std::sqrt(std::max(0.0, shot * s + read));
                const double v = b.black + s + sd * r.gauss();
                d[static_cast<size_t>(y) * w + x] =
                    static_cast<uint16_t>(std::min<double>(b.white, std::max(0.0, std::floor(v + 0.5))));
            }
        b.data.push_back(std::move(d));
        b.iso.push_back(iso);
        b.exposure_s.push_back(0.01 * g);
    }
    return b;
}

// The test phone's calibrated model (camera 0, docs/evidence/G-RAW).
inline holoscope::NoiseModel phone_noise() {
    holoscope::NoiseModel m;
    m.shot_per_iso = 0.005114;
    m.read_per_iso2 = 7.62e-6;
    m.read_floor = 1.497;
    return m;
}

}  // namespace rawtest
