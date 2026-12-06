// SPDX-License-Identifier: Apache-2.0
#include "holoscope/image_io.hpp"

#include <algorithm>
#include <atomic>
#include <cstdio>
#include <cstring>

#include "holoscope/crc32.hpp"
#include "holoscope/parallel.hpp"

#if defined(HOLOSCOPE_HAVE_ZLIB)
#include <zlib.h>
#endif

namespace holoscope {

namespace {
inline uint8_t clamp8(int v) { return static_cast<uint8_t>(v < 0 ? 0 : (v > 255 ? 255 : v)); }

void be32(std::vector<uint8_t>& b, uint32_t v) {
    b.push_back(static_cast<uint8_t>(v >> 24));
    b.push_back(static_cast<uint8_t>(v >> 16));
    b.push_back(static_cast<uint8_t>(v >> 8));
    b.push_back(static_cast<uint8_t>(v));
}

bool chunk(std::FILE* f, const char type[4], const std::vector<uint8_t>& data) {
    std::vector<uint8_t> b;
    be32(b, static_cast<uint32_t>(data.size()));
    b.insert(b.end(), type, type + 4);
    b.insert(b.end(), data.begin(), data.end());
    be32(b, crc32_update(0, b.data() + 4, b.size() - 4));
    return std::fwrite(b.data(), 1, b.size(), f) == b.size();
}

constexpr int kBandRows = 256;
}  // namespace

uint32_t adler32_update(uint32_t adler, const uint8_t* p, size_t n) {
    uint32_t a = adler & 0xFFFF, b = adler >> 16;
    while (n) {
        size_t k = std::min<size_t>(n, 5552);
        n -= k;
        while (k--) {
            a += *p++;
            b += a;
        }
        a %= 65521;
        b %= 65521;
    }
    return (b << 16) | a;
}

void nv21_to_rgb(const uint8_t* y, int y_stride, const uint8_t* vu, int vu_stride, int w, int h, uint8_t* rgb,
                 int threads) {
    if (!y || !vu || !rgb || w <= 0 || h <= 0) return;
    parallel_rows(h, 64, threads, [&](int y0, int y1) {
        for (int r = y0; r < y1; ++r) {
            const uint8_t* yr = y + static_cast<size_t>(r) * y_stride;
            const uint8_t* cr = vu + static_cast<size_t>(r / 2) * vu_stride;
            uint8_t* o = rgb + static_cast<size_t>(r) * w * 3;
            for (int c = 0; c < w; ++c) {
                const int Y = yr[c] << 10;
                const int V = cr[(c / 2) * 2] - 128, U = cr[(c / 2) * 2 + 1] - 128;
                // JFIF: R = Y + 1.402 V; G = Y - 0.344136 U - 0.714136 V; B = Y + 1.772 U (10-bit fixed point)
                o[3 * c + 0] = clamp8((Y + 1436 * V + 512) >> 10);
                o[3 * c + 1] = clamp8((Y - 352 * U - 731 * V + 512) >> 10);
                o[3 * c + 2] = clamp8((Y + 1815 * U + 512) >> 10);
            }
        }
    });
}

bool png_compressed() {
#if defined(HOLOSCOPE_HAVE_ZLIB)
    return true;
#else
    return false;
#endif
}

bool write_png(const std::string& path, const void* pixels, int w, int h, int channels, int bit_depth,
               const PngOptions& opt) {
    if (!pixels || w <= 0 || h <= 0 || (channels != 1 && channels != 3) || (bit_depth != 8 && bit_depth != 16))
        return false;
    const size_t bpp = static_cast<size_t>(channels) * (bit_depth / 8);
    const size_t row = static_cast<size_t>(w) * bpp;
    const int bands = (h + kBandRows - 1) / kBandRows;
    std::vector<std::vector<uint8_t>> out(static_cast<size_t>(bands));
    std::vector<uint32_t> adl(static_cast<size_t>(bands));
    std::vector<size_t> raw_len(static_cast<size_t>(bands));
    std::atomic<bool> bands_ok{true};  // cleared from several bands' threads (issue #92)
    parallel_tasks(bands, opt.threads, [&](int bi) {
        const int y0 = bi * kBandRows, y1 = std::min(h, y0 + kBandRows);
        // Filter "Up" on every row (row 0 has a zero prior row), samples big-endian for 16 bits.
        std::vector<uint8_t> filt(static_cast<size_t>(y1 - y0) * (row + 1));
        std::vector<uint8_t> cur(row), prev(row, 0);
        auto load = [&](int yy, std::vector<uint8_t>& dst) {
            const uint8_t* src = static_cast<const uint8_t*>(pixels) + static_cast<size_t>(yy) * row;
            if (bit_depth == 8) {
                std::memcpy(dst.data(), src, row);
            } else {
                for (size_t i = 0; i < row; i += 2) {
                    uint16_t v;
                    std::memcpy(&v, src + i, 2);
                    dst[i] = static_cast<uint8_t>(v >> 8);
                    dst[i + 1] = static_cast<uint8_t>(v);
                }
            }
        };
        if (y0 > 0) load(y0 - 1, prev);
        for (int yy = y0; yy < y1; ++yy) {
            load(yy, cur);
            uint8_t* o = filt.data() + static_cast<size_t>(yy - y0) * (row + 1);
            o[0] = 2;
            for (size_t i = 0; i < row; ++i) o[1 + i] = static_cast<uint8_t>(cur[i] - prev[i]);
            std::swap(cur, prev);
        }
        adl[static_cast<size_t>(bi)] = adler32_update(1, filt.data(), filt.size());
        raw_len[static_cast<size_t>(bi)] = filt.size();
        std::vector<uint8_t>& dst = out[static_cast<size_t>(bi)];
        const bool last = bi == bands - 1;
#if defined(HOLOSCOPE_HAVE_ZLIB)
        if (opt.level > 0) {
            z_stream zs;
            std::memset(&zs, 0, sizeof zs);
            if (deflateInit2(&zs, std::min(9, opt.level), Z_DEFLATED, -15, 8, Z_DEFAULT_STRATEGY) != Z_OK) {
                bands_ok.store(false);
                return;
            }
            dst.resize(deflateBound(&zs, static_cast<uLong>(filt.size())) + 16);
            zs.next_in = filt.data();
            zs.avail_in = static_cast<uInt>(filt.size());
            zs.next_out = dst.data();
            zs.avail_out = static_cast<uInt>(dst.size());
            const int rc = deflate(&zs, last ? Z_FINISH : Z_SYNC_FLUSH);
            if ((last && rc != Z_STREAM_END) || (!last && rc != Z_OK)) bands_ok.store(false);
            dst.resize(dst.size() - zs.avail_out);
            deflateEnd(&zs);
            return;
        }
#endif
        // Stored deflate blocks of at most 65535 bytes; BFINAL only on the last block of the last band.
        size_t pos = 0;
        do {
            const size_t n = std::min<size_t>(65535, filt.size() - pos);
            const bool final_block = last && pos + n == filt.size();
            dst.push_back(final_block ? 1 : 0);
            dst.push_back(static_cast<uint8_t>(n));
            dst.push_back(static_cast<uint8_t>(n >> 8));
            dst.push_back(static_cast<uint8_t>(~n));
            dst.push_back(static_cast<uint8_t>((~n) >> 8));
            dst.insert(dst.end(), filt.begin() + static_cast<ptrdiff_t>(pos),
                       filt.begin() + static_cast<ptrdiff_t>(pos + n));
            pos += n;
        } while (pos < filt.size());
    });
    if (!bands_ok.load()) return false;
    // Adler-32 of the whole stream: combine band checksums in order (same as zlib's adler32_combine).
    uint32_t adler = 1;
    for (int bi = 0; bi < bands; ++bi) {
        const uint32_t a2 = adl[static_cast<size_t>(bi)];
        const uint64_t len2 = raw_len[static_cast<size_t>(bi)] % 65521;
        uint64_t s1 = adler & 0xFFFF, s2 = adler >> 16;
        const uint64_t t1 = a2 & 0xFFFF, t2 = a2 >> 16;
        uint64_t sum1 = (s1 + t1 + 65521 - 1) % 65521;
        uint64_t sum2 = (len2 * s1 % 65521 + s2 + t2 + 65521 - len2) % 65521;
        adler = static_cast<uint32_t>((sum2 << 16) | sum1);
    }

    std::FILE* f = std::fopen(path.c_str(), "wb");
    if (!f) return false;
    static const uint8_t sig[8] = {0x89, 'P', 'N', 'G', '\r', '\n', 0x1A, '\n'};
    bool ok = std::fwrite(sig, 1, 8, f) == 8;
    std::vector<uint8_t> ihdr;
    be32(ihdr, static_cast<uint32_t>(w));
    be32(ihdr, static_cast<uint32_t>(h));
    ihdr.push_back(static_cast<uint8_t>(bit_depth));
    ihdr.push_back(channels == 3 ? 2 : 0);
    ihdr.push_back(0);
    ihdr.push_back(0);
    ihdr.push_back(0);
    ok = ok && chunk(f, "IHDR", ihdr);
    if (opt.pixels_per_metre > 0) {
        std::vector<uint8_t> p;
        const uint32_t ppm = static_cast<uint32_t>(opt.pixels_per_metre + 0.5);
        be32(p, ppm);
        be32(p, ppm);
        p.push_back(1);  // unit: metre
        ok = ok && chunk(f, "pHYs", p);
    }
    for (const auto& kv : opt.text) {
        std::vector<uint8_t> t(kv.first.begin(), kv.first.end());
        t.push_back(0);  // keyword terminator
        t.push_back(0);  // not compressed
        t.push_back(0);  // compression method
        t.push_back(0);  // empty language tag
        t.push_back(0);  // empty translated keyword
        t.insert(t.end(), kv.second.begin(), kv.second.end());
        ok = ok && chunk(f, "iTXt", t);
    }
    std::vector<uint8_t> idat;
    idat.push_back(0x78);
    idat.push_back(0x01);
    for (const auto& b : out) idat.insert(idat.end(), b.begin(), b.end());
    be32(idat, adler);
    ok = ok && chunk(f, "IDAT", idat);
    ok = ok && chunk(f, "IEND", {});
    return std::fclose(f) == 0 && ok;
}

}  // namespace holoscope
