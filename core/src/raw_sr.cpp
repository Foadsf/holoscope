// holoscope: classical multi-frame super-resolution of a Bayer burst (raw_sr.hpp).
// SPDX-License-Identifier: Apache-2.0
#include "holoscope/raw_sr.hpp"

#include <algorithm>
#include <array>
#include <chrono>
#include <cmath>
#include <cstddef>
#include <utility>

#include "holoscope/parallel.hpp"

namespace holoscope {

int cfa_colour(int cfa, int k) {
    static const int t[4][4] = {{0, 1, 1, 2}, {1, 0, 2, 1}, {1, 2, 0, 1}, {2, 1, 1, 0}};
    if (cfa < 0 || cfa > 3 || k < 0 || k > 3) return -1;
    return t[cfa][k];
}

namespace {

using Clock = std::chrono::steady_clock;

double ms_since(Clock::time_point t0) {
    return std::chrono::duration<double, std::milli>(Clock::now() - t0).count();
}

struct Img {
    int w = 0, h = 0;
    std::vector<float> v;
    void resize(int W, int H) {
        w = W;
        h = H;
        v.assign(static_cast<size_t>(W) * static_cast<size_t>(H), 0.0f);
    }
    float at(int x, int y) const { return v[static_cast<size_t>(y) * static_cast<size_t>(w) + static_cast<size_t>(x)]; }
    float& at(int x, int y) { return v[static_cast<size_t>(y) * static_cast<size_t>(w) + static_cast<size_t>(x)]; }
};

void set_progress(const SrParams& p, int v) {
    if (p.progress) p.progress->store(v);
}

// Half-resolution grey: the mean of each 2x2 quad above black, divided by the frame's gain (reference units).
void grey(const RawFrame& f, int w, int h, int white, double inv_gain, Img& G, std::vector<uint8_t>& clipped,
          int threads) {
    const int W0 = w / 2, H0 = h / 2;
    G.resize(W0, H0);
    clipped.assign(static_cast<size_t>(W0) * static_cast<size_t>(H0), 0);
    const int clip_at = white - 2;
    parallel_rows(H0, 32, threads, [&](int y0, int y1) {
        for (int j = y0; j < y1; ++j) {
            const uint16_t* r0 = f.data + static_cast<size_t>(2 * j) * static_cast<size_t>(f.stride);
            const uint16_t* r1 = r0 + f.stride;
            for (int i = 0; i < W0; ++i) {
                const int a = r0[2 * i], b = r0[2 * i + 1], c = r1[2 * i], d = r1[2 * i + 1];
                const double s = (a - f.black[0]) + (b - f.black[1]) + (c - f.black[2]) + (d - f.black[3]);
                G.at(i, j) = static_cast<float>(0.25 * s * inv_gain);
                if (a >= clip_at || b >= clip_at || c >= clip_at || d >= clip_at)
                    clipped[static_cast<size_t>(j) * static_cast<size_t>(W0) + static_cast<size_t>(i)] = 1;
            }
        }
    });
}

// Separable [1 2 1] / 4 smoothing, edges clamped.
Img smooth121(const Img& a, int threads) {
    Img t, o;
    t.resize(a.w, a.h);
    o.resize(a.w, a.h);
    parallel_rows(a.h, 32, threads, [&](int y0, int y1) {
        for (int y = y0; y < y1; ++y)
            for (int x = 0; x < a.w; ++x) {
                const int xm = std::max(0, x - 1), xp = std::min(a.w - 1, x + 1);
                t.at(x, y) = 0.25f * a.at(xm, y) + 0.5f * a.at(x, y) + 0.25f * a.at(xp, y);
            }
    });
    parallel_rows(a.h, 32, threads, [&](int y0, int y1) {
        for (int y = y0; y < y1; ++y) {
            const int ym = std::max(0, y - 1), yp = std::min(a.h - 1, y + 1);
            for (int x = 0; x < a.w; ++x) o.at(x, y) = 0.25f * t.at(x, ym) + 0.5f * t.at(x, y) + 0.25f * t.at(x, yp);
        }
    });
    return o;
}

Img down2(const Img& a) {
    Img o;
    o.resize(a.w / 2, a.h / 2);
    for (int y = 0; y < o.h; ++y)
        for (int x = 0; x < o.w; ++x)
            o.at(x, y) = 0.25f * (a.at(2 * x, 2 * y) + a.at(2 * x + 1, 2 * y) + a.at(2 * x, 2 * y + 1) +
                                  a.at(2 * x + 1, 2 * y + 1));
    return o;
}

// Mean |F(x + d) - R(x)| over the region at least m pixels inside both borders. Rows summed in order.
double sad(const Img& R, const Img& F, int dx, int dy, int m, int threads) {
    const int y0 = m, y1 = R.h - m, x0 = m, x1 = R.w - m;
    if (y1 <= y0 || x1 <= x0) return 1e300;
    std::vector<double> rows(static_cast<size_t>(y1 - y0), 0.0);
    parallel_rows(y1 - y0, 16, threads, [&](int a, int b) {
        for (int k = a; k < b; ++k) {
            const int y = y0 + k;
            double s = 0;
            for (int x = x0; x < x1; ++x) s += std::fabs(static_cast<double>(F.at(x + dx, y + dy)) - R.at(x, y));
            rows[static_cast<size_t>(k)] = s;
        }
    });
    double s = 0;
    for (double r : rows) s += r;
    return s / (static_cast<double>(y1 - y0) * static_cast<double>(x1 - x0));
}

std::vector<std::pair<int, int>> order(int r) {
    std::vector<std::pair<int, int>> o;
    for (int dy = -r; dy <= r; ++dy)
        for (int dx = -r; dx <= r; ++dx) o.emplace_back(dx, dy);
    std::stable_sort(o.begin(), o.end(), [](const std::pair<int, int>& a, const std::pair<int, int>& b) {
        const int ma = std::abs(a.first) + std::abs(a.second), mb = std::abs(b.first) + std::abs(b.second);
        if (ma != mb) return ma < mb;
        if (a.second != b.second) return a.second < b.second;
        return a.first < b.first;
    });
    return o;
}

// Integer offset (half-resolution pixels) of F against R by a coarse-to-fine SAD search.
std::pair<int, int> global_offset(const Img& R0, const Img& F0, int levels, int search, int threads) {
    std::vector<Img> pr{R0}, pf{F0};
    for (int l = 0; l < levels; ++l) {
        if (pr.back().w < 96 || pr.back().h < 96) break;  // the coarsest level keeps >= 48 px
        pr.push_back(down2(pr.back()));
        pf.push_back(down2(pf.back()));
    }
    int dx = 0, dy = 0;
    for (int l = static_cast<int>(pr.size()) - 1; l >= 0; --l) {
        const int r = l == static_cast<int>(pr.size()) - 1 ? search : 1;
        const int cx = dx, cy = dy;
        double best = 1e300;
        int bx = cx, by = cy;
        const int m = std::max(std::abs(cx), std::abs(cy)) + r + 1;
        for (const auto& o : order(r)) {
            const double c = sad(pr[static_cast<size_t>(l)], pf[static_cast<size_t>(l)], cx + o.first, cy + o.second, m,
                                 threads);
            if (c < best) {
                best = c;
                bx = cx + o.first;
                by = cy + o.second;
            }
        }
        dx = bx;
        dy = by;
        if (l > 0) {
            dx *= 2;
            dy *= 2;
        }
    }
    return {dx, dy};
}

// Keys cubic (a = -0.5) weights for fractional position t in [0, 1).
inline void cubic_w(double t, double w[4]) {
    const double a = -0.5;
    const double t1 = 1 + t, t2 = t, t3 = 1 - t, t4 = 2 - t;
    w[0] = a * t1 * t1 * t1 - 5 * a * t1 * t1 + 8 * a * t1 - 4 * a;
    w[1] = (a + 2) * t2 * t2 * t2 - (a + 3) * t2 * t2 + 1;
    w[2] = (a + 2) * t3 * t3 * t3 - (a + 3) * t3 * t3 + 1;
    w[3] = a * t4 * t4 * t4 - 5 * a * t4 * t4 + 8 * a * t4 - 4 * a;
}

// Bicubic sample; false if the 4x4 support leaves the image.
inline bool sample_cubic(const Img& a, double x, double y, double* out) {
    const double fx = std::floor(x), fy = std::floor(y);
    const int ix = static_cast<int>(fx), iy = static_cast<int>(fy);
    if (ix < 1 || iy < 1 || ix + 2 >= a.w || iy + 2 >= a.h) return false;
    double wx[4], wy[4];
    cubic_w(x - fx, wx);
    cubic_w(y - fy, wy);
    double s = 0;
    for (int j = 0; j < 4; ++j) {
        double r = 0;
        for (int i = 0; i < 4; ++i) r += wx[i] * a.at(ix - 1 + i, iy - 1 + j);
        s += wy[j] * r;
    }
    *out = s;
    return true;
}

// Bicubic sample with the support clamped to the image.
inline double sample_cubic_clamped(const Img& a, double x, double y) {
    const double fx = std::floor(x), fy = std::floor(y);
    const int ix = static_cast<int>(fx), iy = static_cast<int>(fy);
    double wx[4], wy[4];
    cubic_w(x - fx, wx);
    cubic_w(y - fy, wy);
    double s = 0;
    for (int j = 0; j < 4; ++j) {
        const int yy = std::min(a.h - 1, std::max(0, iy - 1 + j));
        double r = 0;
        for (int i = 0; i < 4; ++i) r += wx[i] * a.at(std::min(a.w - 1, std::max(0, ix - 1 + i)), yy);
        s += wy[j] * r;
    }
    return s;
}

inline double sample_bilinear_clamped(const Img& a, double x, double y) {
    x = std::min(static_cast<double>(a.w - 1), std::max(0.0, x));
    y = std::min(static_cast<double>(a.h - 1), std::max(0.0, y));
    const int ix = std::min(a.w - 2, static_cast<int>(x)), iy = std::min(a.h - 2, static_cast<int>(y));
    const double tx = x - ix, ty = y - iy;
    const double v0 = a.at(ix, iy) * (1 - tx) + a.at(ix + 1, iy) * tx;
    const double v1 = a.at(ix, iy + 1) * (1 - tx) + a.at(ix + 1, iy + 1) * tx;
    return v0 * (1 - ty) + v1 * ty;
}

struct Tile {
    double cx = 0, cy = 0;  // centre, half-resolution pixels
    double dx = 0, dy = 0;  // frame position - reference position, half-resolution pixels
    double sd = 0;          // standard deviation of the translation along its weakest direction, half-res pixels
    bool ok = false;
};

// A tile's translation counts only if its own uncertainty (residual variance over the structure tensor's smallest
// eigenvalue) is at most this, in half-resolution pixels: an edge or a flat patch, whose translation along the edge
// is unknown (the aperture problem), does not.
constexpr double kTileMaxSd = 0.05;
// Tiles a frame's map needs before its sub-pixel phase counts in the honesty test.
constexpr int kMinTiles = 4;

// Inverse-compositional Lucas-Kanade translation of one tile, from the global offset.
Tile lk_tile(const Img& R, const Img& F, const std::vector<uint8_t>& Rclip, int x0, int y0, int T, int gdx, int gdy) {
    Tile t;
    t.cx = x0 + (T - 1) / 2.0;
    t.cy = y0 + (T - 1) / 2.0;
    t.dx = gdx;
    t.dy = gdy;
    const int n = T * T;
    std::vector<float> gx(static_cast<size_t>(n)), gy(static_cast<size_t>(n));
    double hxx = 0, hxy = 0, hyy = 0;
    for (int j = 0; j < T; ++j)
        for (int i = 0; i < T; ++i) {
            const int x = x0 + i, y = y0 + j;
            if (Rclip[static_cast<size_t>(y) * static_cast<size_t>(R.w) + static_cast<size_t>(x)]) return t;
            const float a = 0.5f * (R.at(x + 1, y) - R.at(x - 1, y)), b = 0.5f * (R.at(x, y + 1) - R.at(x, y - 1));
            gx[static_cast<size_t>(j * T + i)] = a;
            gy[static_cast<size_t>(j * T + i)] = b;
            hxx += static_cast<double>(a) * a;
            hxy += static_cast<double>(a) * b;
            hyy += static_cast<double>(b) * b;
        }
    const double det = hxx * hyy - hxy * hxy, tr = hxx + hyy;
    if (!(det > 0)) return t;
    const double lmin = (tr - std::sqrt(std::max(0.0, tr * tr - 4 * det))) / 2;
    if (!(lmin > 0)) return t;
    double dx = gdx, dy = gdy, last = 1e9, e2 = 0;
    for (int it = 0; it < 20; ++it) {
        double bx = 0, by = 0;
        e2 = 0;
        for (int j = 0; j < T; ++j)
            for (int i = 0; i < T; ++i) {
                double v;
                if (!sample_cubic(F, x0 + i + dx, y0 + j + dy, &v)) return t;
                const double e = v - R.at(x0 + i, y0 + j);
                bx += gx[static_cast<size_t>(j * T + i)] * e;
                by += gy[static_cast<size_t>(j * T + i)] * e;
                e2 += e * e;
            }
        const double ux = (hyy * bx - hxy * by) / det, uy = (hxx * by - hxy * bx) / det;
        dx -= ux;
        dy -= uy;
        last = ux * ux + uy * uy;
        if (std::fabs(dx - gdx) > 4 || std::fabs(dy - gdy) > 4) return t;  // diverged
        if (last < 1e-8) break;
    }
    if (last > 1e-4) return t;  // not converged to 0.01 half-pixel
    t.dx = dx;
    t.dy = dy;
    // residual variance (noise, aliasing, model error) over the information along the weakest direction
    t.sd = std::sqrt(e2 / n / lmin);
    t.ok = t.sd <= kTileMaxSd;
    return t;
}

// Solves the 3x3 system M x = b (partial pivoting); false if singular.
bool solve3(double M[3][3], double b[3], double x[3]) {
    int p[3] = {0, 1, 2};
    for (int c = 0; c < 3; ++c) {
        int best = c;
        for (int r = c + 1; r < 3; ++r)
            if (std::fabs(M[p[r]][c]) > std::fabs(M[p[best]][c])) best = r;
        std::swap(p[c], p[best]);
        if (std::fabs(M[p[c]][c]) < 1e-12) return false;
        for (int r = c + 1; r < 3; ++r) {
            const double f = M[p[r]][c] / M[p[c]][c];
            for (int k = c; k < 3; ++k) M[p[r]][k] -= f * M[p[c]][k];
            b[p[r]] -= f * b[p[c]];
        }
    }
    for (int c = 2; c >= 0; --c) {
        double s = b[p[c]];
        for (int k = c + 1; k < 3; ++k) s -= M[p[c]][k] * x[k];
        x[c] = s / M[p[c]][c];
    }
    return true;
}

double median(std::vector<double> v) {
    if (v.empty()) return 0;
    const size_t m = v.size() / 2;
    std::nth_element(v.begin(), v.begin() + static_cast<std::ptrdiff_t>(m), v.end());
    double hi = v[m];
    if (v.size() % 2 == 1) return hi;
    double lo = *std::max_element(v.begin(), v.begin() + static_cast<std::ptrdiff_t>(m));
    return 0.5 * (lo + hi);
}

// Fits the frame's map (reference raw -> frame raw) to the tiles' translations.
void fit_map(const std::vector<Tile>& tiles, int gdx, int gdy, SrFrame& fr) {
    struct P {
        double xr, yr, xf, yf, w;
    };
    std::vector<P> pts;
    for (const Tile& t : tiles)
        if (t.ok)  // weight: inverse variance, relative to the largest admitted (kTileMaxSd)
            pts.push_back({2 * t.cx + 0.5, 2 * t.cy + 0.5, 2 * (t.cx + t.dx) + 0.5, 2 * (t.cy + t.dy) + 0.5,
                           (kTileMaxSd * kTileMaxSd) / std::max(1e-6, t.sd * t.sd)});
    fr.tiles = static_cast<int>(pts.size());
    auto set_translation = [&](double tx, double ty, const char* model) {
        fr.A[0] = 1;
        fr.A[1] = 0;
        fr.A[2] = tx;
        fr.A[3] = 0;
        fr.A[4] = 1;
        fr.A[5] = ty;
        fr.model = model;
    };
    if (pts.empty()) {
        set_translation(2.0 * gdx, 2.0 * gdy, "global");
        fr.tiles_used = 0;
        return;
    }
    std::vector<char> keep(pts.size(), 1);
    auto residuals = [&](const double* A) {
        std::vector<double> r(pts.size());
        for (size_t k = 0; k < pts.size(); ++k) {
            const double ex = A[0] * pts[k].xr + A[1] * pts[k].yr + A[2] - pts[k].xf;
            const double ey = A[3] * pts[k].xr + A[4] * pts[k].yr + A[5] - pts[k].yf;
            r[k] = std::sqrt(ex * ex + ey * ey);
        }
        return r;
    };
    auto reject = [&](const std::vector<double>& r) {
        std::vector<double> kr;
        for (size_t k = 0; k < r.size(); ++k)
            if (keep[k]) kr.push_back(r[k]);
        const double thr = std::max(0.25, 3 * 1.4826 * median(kr));
        bool changed = false;
        for (size_t k = 0; k < r.size(); ++k) {
            const char nk = r[k] <= thr ? 1 : 0;
            if (nk != keep[k]) changed = true;
            keep[k] = nk;
        }
        return changed;
    };
    auto translation = [&]() {
        for (int it = 0; it < 4; ++it) {
            double sx = 0, sy = 0, sw = 0;
            for (size_t k = 0; k < pts.size(); ++k)
                if (keep[k]) {
                    sx += pts[k].w * (pts[k].xf - pts[k].xr);
                    sy += pts[k].w * (pts[k].yf - pts[k].yr);
                    sw += pts[k].w;
                }
            if (!(sw > 0)) break;
            const double A[6] = {1, 0, sx / sw, 0, 1, sy / sw};
            set_translation(A[2], A[5], "translation");
            if (!reject(residuals(A))) break;
        }
    };
    bool affine = false;
    for (int it = 0; it < 4; ++it) {
        int n = 0;
        double mx = 0, my = 0, sw = 0;
        for (size_t k = 0; k < pts.size(); ++k)
            if (keep[k]) {
                ++n;
                mx += pts[k].w * pts[k].xr;
                my += pts[k].w * pts[k].yr;
                sw += pts[k].w;
            }
        if (n < 6 || !(sw > 0)) {
            affine = false;
            break;
        }
        mx /= sw;
        my /= sw;
        double M[3][3] = {{0, 0, 0}, {0, 0, 0}, {0, 0, 0}}, bx[3] = {0, 0, 0}, by[3] = {0, 0, 0};
        for (size_t k = 0; k < pts.size(); ++k)
            if (keep[k]) {
                const double u[3] = {pts[k].xr - mx, pts[k].yr - my, 1};
                for (int a = 0; a < 3; ++a) {
                    for (int b = 0; b < 3; ++b) M[a][b] += pts[k].w * u[a] * u[b];
                    bx[a] += pts[k].w * u[a] * pts[k].xf;
                    by[a] += pts[k].w * u[a] * pts[k].yf;
                }
            }
        double M2[3][3];
        for (int a = 0; a < 3; ++a)
            for (int b = 0; b < 3; ++b) M2[a][b] = M[a][b];
        double px[3], py[3];
        if (!solve3(M, bx, px) || !solve3(M2, by, py)) {
            affine = false;
            break;
        }
        // centred -> absolute coordinates
        const double A[6] = {px[0], px[1], px[2] - px[0] * mx - px[1] * my,
                             py[0], py[1], py[2] - py[0] * mx - py[1] * my};
        // a hand-held tremor barely rotates or scales the image: a fit that does is not trusted
        if (std::fabs(A[0] - 1) > 0.02 || std::fabs(A[4] - 1) > 0.02 || std::fabs(A[1]) > 0.02 ||
            std::fabs(A[3]) > 0.02) {
            affine = false;
            break;
        }
        for (int k = 0; k < 6; ++k) fr.A[k] = A[k];
        fr.model = "affine";
        affine = true;
        if (!reject(residuals(A))) break;
    }
    if (!affine) {
        std::fill(keep.begin(), keep.end(), 1);
        translation();
    }
    const std::vector<double> r = residuals(fr.A);
    double s = 0;
    int n = 0;
    for (size_t k = 0; k < r.size(); ++k)
        if (keep[k]) {
            s += r[k] * r[k];
            ++n;
        }
    fr.tiles_used = n;
    fr.resid_rms = n ? std::sqrt(s / n) : 0;
}

void apply(const double* A, double x, double y, double* ox, double* oy) {
    *ox = A[0] * x + A[1] * y + A[2];
    *oy = A[3] * x + A[4] * y + A[5];
}

// Bilinear demosaic of one frame: three full-resolution planes, DN above black x inv_gain.
std::array<Img, 3> demosaic(const RawFrame& f, int w, int h, int cfa, double inv_gain, int threads) {
    std::array<Img, 3> out;
    for (auto& p : out) p.resize(w, h);
    int col[4];
    for (int k = 0; k < 4; ++k) col[k] = cfa_colour(cfa, k);
    auto val = [&](int x, int y) {
        const int k = ((y & 1) << 1) | (x & 1);
        return (f.data[static_cast<size_t>(y) * static_cast<size_t>(f.stride) + static_cast<size_t>(x)] - f.black[k]) *
               inv_gain;
    };
    parallel_rows(h, 32, threads, [&](int y0, int y1) {
        for (int y = y0; y < y1; ++y)
            for (int x = 0; x < w; ++x) {
                double s[3] = {0, 0, 0}, n[3] = {0, 0, 0};
                // own sample, then the 3x3 neighbours with bilinear weights (cross 2, diagonal 1)
                for (int dy = -1; dy <= 1; ++dy)
                    for (int dx = -1; dx <= 1; ++dx) {
                        const int xx = x + dx, yy = y + dy;
                        if (xx < 0 || yy < 0 || xx >= w || yy >= h) continue;
                        const int c = col[((yy & 1) << 1) | (xx & 1)];
                        const double wgt = (dx == 0 && dy == 0) ? 4 : (dx == 0 || dy == 0) ? 2 : 1;
                        s[c] += wgt * val(xx, yy);
                        n[c] += wgt;
                    }
                const int own = col[((y & 1) << 1) | (x & 1)];
                for (int c = 0; c < 3; ++c) {
                    float v = n[c] > 0 ? static_cast<float>(s[c] / n[c]) : 0.0f;
                    if (c == own) v = static_cast<float>(val(x, y));
                    out[static_cast<size_t>(c)].at(x, y) = v;
                }
            }
    });
    return out;
}

}  // namespace

bool super_res(const std::vector<RawFrame>& frames, int w, int h, int white, int cfa, const NoiseModel& nm,
               const SrParams& p, std::vector<float>& sr, std::vector<float>* base, SrStats* st) {
    const int n = static_cast<int>(frames.size());
    if (n < 1 || w < 64 || h < 64 || (w & 1) || (h & 1) || p.ref < 0 || p.ref >= n || cfa_colour(cfa, 0) < 0 ||
        p.tile < 8 || !(p.sigma_g > 0) || !(p.sigma_rb > 0) || !(p.base_weight > 0))
        return false;
    for (const auto& f : frames)
        if (!f.data || f.stride < w) return false;
    const RawFrame& R = frames[static_cast<size_t>(p.ref)];
    const double ref_e = R.exposure_s * R.iso;
    std::vector<double> gain(static_cast<size_t>(n), 1.0);
    for (int i = 0; i < n; ++i) {
        const double e = frames[static_cast<size_t>(i)].exposure_s * frames[static_cast<size_t>(i)].iso;
        if (ref_e > 0 && e > 0) gain[static_cast<size_t>(i)] = e / ref_e;
        if (gain[static_cast<size_t>(i)] < 1.0 / 64 || gain[static_cast<size_t>(i)] > 32) return false;
    }
    SrStats local;
    SrStats& S = st ? *st : local;
    S = SrStats();
    S.frames.assign(static_cast<size_t>(n), SrFrame());
    const int threads = p.threads;
    set_progress(p, 0);

    // 1. grey images
    auto t0 = Clock::now();
    std::vector<Img> G(static_cast<size_t>(n)), Gs(static_cast<size_t>(n));
    std::vector<std::vector<uint8_t>> C(static_cast<size_t>(n));
    for (int i = 0; i < n; ++i) {
        grey(frames[static_cast<size_t>(i)], w, h, white, 1.0 / gain[static_cast<size_t>(i)], G[static_cast<size_t>(i)],
             C[static_cast<size_t>(i)], threads);
        Gs[static_cast<size_t>(i)] = smooth121(smooth121(G[static_cast<size_t>(i)], threads), threads);
    }
    S.ms_grey = ms_since(t0);
    set_progress(p, 5);

    // 2. registration
    t0 = Clock::now();
    const int W0 = w / 2, H0 = h / 2, T = p.tile;
    const int margin = 8;
    const int tx_n = std::max(0, (W0 - 2 * margin) / T), ty_n = std::max(0, (H0 - 2 * margin) / T);
    const int gx0 = (W0 - tx_n * T) / 2, gy0 = (H0 - ty_n * T) / 2;
    const Img& Rs = Gs[static_cast<size_t>(p.ref)];
    for (int i = 0; i < n; ++i) {
        SrFrame& fr = S.frames[static_cast<size_t>(i)];
        if (i == p.ref) {
            fr.model = "identity";
            fr.mean_weight = 1;
            continue;
        }
        const auto go = global_offset(Rs, Gs[static_cast<size_t>(i)], p.coarse_levels, p.coarse_search, threads);
        fr.global_dx = go.first;
        fr.global_dy = go.second;
        std::vector<Tile> tiles(static_cast<size_t>(tx_n) * static_cast<size_t>(ty_n));
        parallel_tasks(static_cast<int>(tiles.size()), threads, [&](int k) {
            const int ti = k % tx_n, tj = k / tx_n;
            tiles[static_cast<size_t>(k)] = lk_tile(Rs, Gs[static_cast<size_t>(i)], C[static_cast<size_t>(p.ref)],
                                                    gx0 + ti * T, gy0 + tj * T, T, go.first, go.second);
        });
        fit_map(tiles, go.first, go.second, fr);
        set_progress(p, 5 + 35 * (i + 1) / n);
    }
    S.ms_register = ms_since(t0);
    // a frame without a measured sub-pixel map would add its samples at the wrong places: it is left out
    std::vector<char> usable(static_cast<size_t>(n), 1);
    for (int i = 0; i < n; ++i) {
        const SrFrame& fr = S.frames[static_cast<size_t>(i)];
        if (i != p.ref && (fr.model == "global" || fr.tiles_used < kMinTiles)) usable[static_cast<size_t>(i)] = 0;
    }

    // 3. robustness weights per frame (half resolution, reference grid)
    t0 = Clock::now();
    const Img& Rg = G[static_cast<size_t>(p.ref)];
    std::vector<Img> Wm(static_cast<size_t>(n));
    for (int i = 0; i < n; ++i) {
        if (i == p.ref || !usable[static_cast<size_t>(i)]) continue;
        const SrFrame& fr = S.frames[static_cast<size_t>(i)];
        const Img& F = G[static_cast<size_t>(i)];
        const std::vector<uint8_t>& Cf = C[static_cast<size_t>(i)];
        Img D;
        D.resize(W0, H0);
        std::vector<uint8_t> valid(static_cast<size_t>(W0) * static_cast<size_t>(H0), 0);
        parallel_rows(H0, 32, threads, [&](int y0, int y1) {
            for (int j = y0; j < y1; ++j)
                for (int ii = 0; ii < W0; ++ii) {
                    const size_t k = static_cast<size_t>(j) * static_cast<size_t>(W0) + static_cast<size_t>(ii);
                    if (C[static_cast<size_t>(p.ref)][k]) continue;
                    double xf, yf;
                    apply(fr.A, 2 * ii + 0.5, 2 * j + 0.5, &xf, &yf);
                    const double hx = (xf - 0.5) / 2, hy = (yf - 0.5) / 2;
                    const int nx = static_cast<int>(std::lround(hx)), ny = static_cast<int>(std::lround(hy));
                    if (nx < 0 || ny < 0 || nx >= W0 || ny >= H0) continue;
                    if (Cf[static_cast<size_t>(ny) * static_cast<size_t>(W0) + static_cast<size_t>(nx)]) continue;
                    double v;
                    if (!sample_cubic(F, hx, hy, &v)) continue;
                    D.at(ii, j) = static_cast<float>(v - Rg.at(ii, j));
                    valid[k] = 1;
                }
        });
        // noise: from the model, or (no valid model) from the spread of the differences themselves
        double flat_var = 0;
        const bool model_ok = nm.valid();
        if (!model_ok) {
            std::vector<double> ad;
            for (size_t k = 0; k < valid.size(); k += 3)
                if (valid[k]) ad.push_back(std::fabs(static_cast<double>(D.v[k])));
            const double s = 1.4826 * median(ad);
            flat_var = s * s;
        }
        const double gi = gain[static_cast<size_t>(i)];
        const RawFrame& Fi = frames[static_cast<size_t>(i)];
        Img& Wf = Wm[static_cast<size_t>(i)];
        Wf.resize(W0, H0);
        std::vector<double> rowsum(static_cast<size_t>(H0), 0.0);
        parallel_rows(H0, 32, threads, [&](int y0, int y1) {
            for (int j = y0; j < y1; ++j) {
                double rs = 0;
                for (int ii = 0; ii < W0; ++ii) {
                    double s = 0, m = 0, m2 = 0;
                    int cnt = 0, cr = 0;
                    for (int dj = -1; dj <= 1; ++dj)
                        for (int di = -1; di <= 1; ++di) {
                            const int x = ii + di, y = j + dj;
                            if (x < 0 || y < 0 || x >= W0 || y >= H0) continue;
                            const double rv = Rg.at(x, y);
                            m += rv;
                            m2 += rv * rv;
                            ++cr;
                            const size_t k = static_cast<size_t>(y) * static_cast<size_t>(W0) + static_cast<size_t>(x);
                            if (!valid[k]) continue;
                            s += D.v[k];
                            ++cnt;
                        }
                    float wv = 0;
                    if (cnt > 0) {
                        const double mean_d = s / cnt;
                        const double rm = m / cr, vloc = std::max(0.0, m2 / cr - rm * rm);
                        const double x = std::max(0.0, rm);
                        double var_diff;
                        if (model_ok) {
                            const double vr = nm.shot(R.iso) * x + nm.read(R.iso);
                            const double vf = (nm.shot(Fi.iso) * gi * x + nm.read(Fi.iso)) / (gi * gi);
                            var_diff = (vr + vf) / 4;
                        } else {
                            var_diff = flat_var;
                        }
                        const double denom = var_diff / cnt + p.alias_tol * p.alias_tol * vloc;
                        const double z = denom > 0 ? std::fabs(mean_d) / std::sqrt(denom) : 0;
                        wv = static_cast<float>(std::min(1.0, std::max(0.0, (5 - z) / 2)));
                    }
                    Wf.at(ii, j) = wv;
                    rs += wv;
                }
                rowsum[static_cast<size_t>(j)] = rs;
            }
        });
        double tot = 0;
        for (double r : rowsum) tot += r;
        S.frames[static_cast<size_t>(i)].mean_weight = tot / (static_cast<double>(W0) * H0);
    }
    S.ms_weights = ms_since(t0);
    set_progress(p, 50);

    // 4. the reference's own 2x upscale, then the gather
    t0 = Clock::now();
    const std::array<Img, 3> dm = demosaic(R, w, h, cfa, 1.0, threads);
    const int OW = 2 * w, OH = 2 * h;
    S.out_w = OW;
    S.out_h = OH;
    sr.assign(static_cast<size_t>(OW) * static_cast<size_t>(OH) * 3, 0.0f);
    if (base) base->assign(sr.size(), 0.0f);
    // kernel tables over squared distance in 1/256 raw px^2, out to 4 px^2 (radius 2)
    // the kernels narrow as more frames sample the scene: sigma x sqrt(2 / frames), not below the minimum
    int n_used = 0;
    for (char u : usable) n_used += u ? 1 : 0;
    const double shrink = std::sqrt(2.0 / std::max(1, n_used));
    const double sg = std::max(p.sigma_g_min, std::min(p.sigma_g, p.sigma_g * shrink));
    const double srb = std::max(p.sigma_rb_min, std::min(p.sigma_rb, p.sigma_rb * shrink));
    S.sigma_g = sg;
    S.sigma_rb = srb;
    const int LUTN = 1025;
    std::vector<float> lut_g(LUTN), lut_rb(LUTN);
    for (int k = 0; k < LUTN; ++k) {
        const double d2 = k / 256.0;
        lut_g[static_cast<size_t>(k)] = static_cast<float>(std::exp(-d2 / (2 * sg * sg)));
        lut_rb[static_cast<size_t>(k)] = static_cast<float>(std::exp(-d2 / (2 * srb * srb)));
    }
    int col[4];
    for (int k = 0; k < 4; ++k) col[k] = cfa_colour(cfa, k);
    const int clip_at = white - 2;
    const int band = 16;
    const int bands = (OH + band - 1) / band;
    std::vector<int64_t> holes(static_cast<size_t>(bands), 0);
    std::atomic<int> done{0};
    parallel_tasks(bands, threads, [&](int b) {
        int64_t hb = 0;
        for (int Y = b * band; Y < std::min(OH, (b + 1) * band); ++Y) {
            const double yr = (Y + 0.5) / 2 - 0.5;
            for (int X = 0; X < OW; ++X) {
                const double xr = (X + 0.5) / 2 - 0.5;
                double base_c[3];
                for (int c = 0; c < 3; ++c) base_c[c] = sample_cubic_clamped(dm[static_cast<size_t>(c)], xr, yr);
                // num/den per colour with the colour's own kernel; green also with the red/blue kernel (gs) so that
                // red and blue can take green's detail: c = c_soft + (g_sharp - g_soft)
                double num[3] = {0, 0, 0}, den[3] = {0, 0, 0}, gsn = 0, gsd = 0;
                for (int i = 0; i < n; ++i) {
                    if (!usable[static_cast<size_t>(i)]) continue;
                    const RawFrame& f = frames[static_cast<size_t>(i)];
                    double wf = 1;
                    if (i != p.ref) {
                        wf = sample_bilinear_clamped(Wm[static_cast<size_t>(i)], (xr - 0.5) / 2, (yr - 0.5) / 2);
                        if (wf <= 0) continue;
                    }
                    double qx, qy;
                    apply(S.frames[static_cast<size_t>(i)].A, xr, yr, &qx, &qy);
                    const int ix = static_cast<int>(std::floor(qx)), iy = static_cast<int>(std::floor(qy));
                    const double ig = 1.0 / gain[static_cast<size_t>(i)];
                    for (int sy = iy - 1; sy <= iy + 2; ++sy) {
                        if (sy < 0 || sy >= h) continue;
                        const uint16_t* row = f.data + static_cast<size_t>(sy) * static_cast<size_t>(f.stride);
                        const double ddy = sy - qy;
                        for (int sx = ix - 1; sx <= ix + 2; ++sx) {
                            if (sx < 0 || sx >= w) continue;
                            const int raw = row[sx];
                            if (raw >= clip_at) continue;
                            const double ddx = sx - qx, d2 = ddx * ddx + ddy * ddy;
                            const int li = static_cast<int>(d2 * 256);
                            if (li >= LUTN) continue;
                            const int k = ((sy & 1) << 1) | (sx & 1);
                            const int c = col[k];
                            const double v = (raw - f.black[k]) * ig;
                            if (c == 1) {
                                const double kg = wf * lut_g[static_cast<size_t>(li)];
                                num[1] += kg * v;
                                den[1] += kg;
                                const double ks = wf * lut_rb[static_cast<size_t>(li)];
                                gsn += ks * v;
                                gsd += ks;
                            } else {
                                const double kc = wf * lut_rb[static_cast<size_t>(li)];
                                num[c] += kc * v;
                                den[c] += kc;
                            }
                        }
                    }
                }
                const double bw = p.base_weight;
                const double g = (num[1] + bw * base_c[1]) / (den[1] + bw);
                const double gsoft = (gsn + bw * base_c[1]) / (gsd + bw);
                float* o = &sr[(static_cast<size_t>(Y) * static_cast<size_t>(OW) + static_cast<size_t>(X)) * 3];
                o[1] = static_cast<float>(g);
                for (int c : {0, 2}) {
                    const double soft = (num[c] + bw * base_c[c]) / (den[c] + bw);
                    o[c] = static_cast<float>(soft + (g - gsoft));
                }
                for (int c = 0; c < 3; ++c)
                    if (den[c] < bw) ++hb;
                if (base) {
                    float* q = &(*base)[(static_cast<size_t>(Y) * static_cast<size_t>(OW) + static_cast<size_t>(X)) * 3];
                    for (int c = 0; c < 3; ++c) q[c] = static_cast<float>(base_c[c]);
                }
            }
        }
        holes[static_cast<size_t>(b)] = hb;
        const int d = done.fetch_add(1) + 1;
        set_progress(p, 50 + 49 * d / bands);
    });
    int64_t ht = 0;
    for (int64_t v : holes) ht += v;
    S.hole_fraction = static_cast<double>(ht) / (3.0 * OW * OH);
    S.ms_gather = ms_since(t0);

    // 5. the phase test: does the burst sample the scene at enough sub-pixel phases to add resolution?
    const int PX = 8, PY = 6;
    S.points = PX * PY;
    S.classes.assign(static_cast<size_t>(S.points), 0);
    int good = 0;
    for (int j = 0; j < PY; ++j)
        for (int i = 0; i < PX; ++i) {
            const double x = (i + 0.5) * w / PX, y = (j + 0.5) * h / PY;
            int mask = 0;
            for (int f = 0; f < n; ++f) {
                const SrFrame& fr = S.frames[static_cast<size_t>(f)];
                // a frame counts only with a measured sub-pixel map (enough tiles) and mostly kept samples
                if (f != p.ref && (fr.mean_weight < 0.5 || fr.model == "global" || fr.tiles_used < kMinTiles)) continue;
                double qx, qy;
                apply(fr.A, x, y, &qx, &qy);
                const double fx = (qx - x) - std::floor(qx - x), fy = (qy - y) - std::floor(qy - y);
                const int cx = (fx >= 0.25 && fx < 0.75) ? 1 : 0, cy = (fy >= 0.25 && fy < 0.75) ? 1 : 0;
                mask |= 1 << (cx + 2 * cy);
            }
            const int cnt = (mask & 1) + ((mask >> 1) & 1) + ((mask >> 2) & 1) + ((mask >> 3) & 1);
            S.classes[static_cast<size_t>(j * PX + i)] = cnt;
            if (cnt >= 3) ++good;
        }
    S.gain_fraction = static_cast<double>(good) / S.points;
    S.gain = n > 1 && S.gain_fraction >= p.min_gain_fraction;
    S.verdict = S.gain ? "gain" : "no_gain";
    set_progress(p, 100);
    return true;
}

void render_srgb(const float* rgb, size_t n, const double wb[3], const double ccm[9], double gain, uint8_t* out,
                 int threads) {
    // sRGB transfer table over [0, 1] in 1/4096 steps
    static const std::vector<uint8_t> lut = [] {
        std::vector<uint8_t> t(4097);
        for (int k = 0; k <= 4096; ++k) {
            const double x = k / 4096.0;
            const double y = x <= 0.0031308 ? 12.92 * x : 1.055 * std::pow(x, 1 / 2.4) - 0.055;
            t[static_cast<size_t>(k)] = static_cast<uint8_t>(std::lround(std::min(1.0, std::max(0.0, y)) * 255));
        }
        return t;
    }();
    double M[9];
    for (int r = 0; r < 3; ++r)
        for (int c = 0; c < 3; ++c) M[3 * r + c] = ccm[3 * r + c] * wb[c] * gain;
    const int rows = static_cast<int>((n + 4095) / 4096);
    parallel_tasks(rows, threads, [&](int t) {
        const size_t a = static_cast<size_t>(t) * 4096, b = std::min(n, a + 4096);
        for (size_t k = a; k < b; ++k) {
            const float* p = rgb + 3 * k;
            for (int r = 0; r < 3; ++r) {
                const double v = M[3 * r] * p[0] + M[3 * r + 1] * p[1] + M[3 * r + 2] * p[2];
                const int li = static_cast<int>(std::lround(std::min(1.0, std::max(0.0, v)) * 4096));
                out[3 * k + static_cast<size_t>(r)] = lut[static_cast<size_t>(li)];
            }
        }
    });
}

double render_gain(const float* rgb, size_t n, const double wb[3], const double ccm[9], double q, double target,
                   double range, double lo, double hi) {
    if (!(range > 0)) range = 1;
    std::vector<double> y;
    for (size_t k = 0; k < n; k += 7) {
        const float* p = rgb + 3 * k;
        double c[3];
        for (int r = 0; r < 3; ++r)
            c[r] = ccm[3 * r] * wb[0] * p[0] + ccm[3 * r + 1] * wb[1] * p[1] + ccm[3 * r + 2] * wb[2] * p[2];
        y.push_back(0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]);
    }
    double g = hi / range;
    if (!y.empty()) {
        const size_t m = std::min(y.size() - 1, static_cast<size_t>(q * static_cast<double>(y.size())));
        std::nth_element(y.begin(), y.begin() + static_cast<std::ptrdiff_t>(m), y.end());
        if (y[m] > 0) g = target / y[m];
    }
    return std::min(hi / range, std::max(lo / range, g));
}

}  // namespace holoscope
