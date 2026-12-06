// SPDX-License-Identifier: Apache-2.0
// Plane measurement: known geometry projected into a synthetic camera must map back to the same millimetres.
// --wrong-orientation (negative control) builds the gravity direction with SENSOR_ORIENTATION 0 instead of 90,
// which must break the round trip.
#include <cmath>
#include <cstdio>

#include "check.hpp"
#include "holoscope/measure.hpp"

using holoscope::PlaneModel;

namespace {

double dot(const double a[3], const double b[3]) { return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]; }

// Forward model: plane point (X, Y) -> distorted image point (inverse of to_plane).
void project(const PlaneModel& m, double X, double Y, double* x, double* y) {
    const double* d = m.down;
    double e1[3] = {1.0 - d[0] * d[0], -d[0] * d[1], -d[0] * d[2]};
    const double n = std::sqrt(dot(e1, e1));
    for (double& v : e1) v /= n;
    const double e2[3] = {d[1] * e1[2] - d[2] * e1[1], d[2] * e1[0] - d[0] * e1[2], d[0] * e1[1] - d[1] * e1[0]};
    double W[3];
    for (int i = 0; i < 3; ++i) W[i] = m.height_mm * d[i] + X * e1[i] + Y * e2[i];
    const double xu = m.cx + m.f * W[0] / W[2], yu = m.cy + m.f * W[1] / W[2];
    double xd = xu, yd = yu;  // invert the radial model by fixed-point iteration
    for (int it = 0; it < 50; ++it) {
        const double dx = xd - m.cx, dy = yd - m.cy;
        const double r2 = (dx * dx + dy * dy) / (m.norm * m.norm);
        const double s = 1.0 + m.k1 * r2 + m.k2 * r2 * r2;
        xd = m.cx + (xu - m.cx) / s;
        yd = m.cy + (yu - m.cy) / s;
    }
    *x = xd;
    *y = yd;
}

}  // namespace

int main(int argc, char** argv) {
    const bool wrong = check::has_flag(argc, argv, "--wrong-orientation");

    // A level camera without distortion: 100 px at f = 1000 px and H = 100 mm is 10 mm.
    PlaneModel lvl;
    lvl.cx = 2015.5;
    lvl.cy = 1511.5;
    lvl.norm = 2520.0;
    lvl.f = 1000.0;
    lvl.height_mm = 100.0;
    CHECK(std::fabs(holoscope::plane_distance(lvl, 2015.5, 1511.5, 2115.5, 1511.5) - 10.0) < 1e-12);
    double X, Y;
    CHECK(holoscope::to_plane(lvl, 2115.5, 1611.5, &X, &Y) && std::fabs(X - 10.0) < 1e-12 && std::fabs(Y - 10.0) < 1e-12);

    // The test phone's reading: accelerometer (0.22, 2.78, 9.81) m/s^2, back camera, SENSOR_ORIENTATION 90.
    const double accel[3] = {0.22, 2.78, 9.81};
    double truth_down[3];
    CHECK(holoscope::camera_down(90, true, accel, truth_down));
    const double gn = std::sqrt(accel[0] * accel[0] + accel[1] * accel[1] + accel[2] * accel[2]);
    CHECK(std::fabs(truth_down[0] - accel[1] / gn) < 1e-12);  // camera x = device -y; down = -accel
    CHECK(std::fabs(truth_down[1] - accel[0] / gn) < 1e-12);  // camera y = device -x
    CHECK(std::fabs(truth_down[2] - accel[2] / gn) < 1e-12);  // camera z = device -z
    CHECK(std::fabs(holoscope::tilt_deg(truth_down) - 15.87) < 0.01);
    const double flat[3] = {0.0, 0.0, 9.81};
    double d0[3];
    CHECK(holoscope::camera_down(90, true, flat, d0) && std::fabs(d0[2] - 1.0) < 1e-12);
    const double zero[3] = {0.0, 0.0, 0.0};
    CHECK(!holoscope::camera_down(90, true, zero, d0));

    PlaneModel m;
    m.k1 = 0.006;
    m.k2 = -0.01;
    m.cx = 2015.5;
    m.cy = 1511.5;
    m.norm = 0.5 * std::hypot(4032.0, 3024.0);
    m.f = 3400.0;
    m.height_mm = 107.5;
    for (int i = 0; i < 3; ++i) m.down[i] = truth_down[i];

    PlaneModel used = m;  // what the measuring side believes
    if (wrong) holoscope::camera_down(0, true, accel, used.down);

    double worst = 0.0;
    for (double gx = -40.0; gx <= 40.0; gx += 8.0) {
        for (double gy = -30.0; gy <= 30.0; gy += 6.0) {
            double x0, y0, x1, y1;
            project(m, gx, gy, &x0, &y0);
            project(m, gx + 10.0, gy, &x1, &y1);  // a 10 mm segment along the plane's first axis
            if (x0 < 0 || x0 > 4031 || y0 < 0 || y0 > 3023 || x1 < 0 || x1 > 4031 || y1 < 0 || y1 > 3023) continue;
            const double len = holoscope::plane_distance(used, x0, y0, x1, y1);
            const double e = std::fabs(len - 10.0);
            if (!(e <= worst)) worst = e;  // NaN-safe
            double px, py;
            holoscope::to_plane(used, x0, y0, &px, &py);
            const double pe = std::hypot(px - gx, py - gy);
            if (!(pe <= worst)) worst = pe;
        }
    }
    std::printf("worst round-trip error %.3g mm\n", worst);
    CHECK(worst < 1e-6);

    double sx, sy;
    holoscope::local_mm_per_px(m, 2015.5, 1511.5, &sx, &sy);
    CHECK(sx > 0.02 && sx < 0.05 && sy > 0.02 && sy < 0.05);

    // Gravity along the camera x axis (the phone on its side) gave NaN plane coordinates for a hit (issue #91); also
    // just off it, on both sides of the switch to the camera y axis. Truth without plane axes: the plane points
    // h d + a u + b v, with u = (-d1, d0, 0) and v = z both normal to d, are hypot(12, 40) mm apart.
    const double eps[4] = {0.0, 0.0, 1e-7, 1e-5};
    for (int k = 0; k < 4; ++k) {
        const double sgn = k == 1 ? -1.0 : 1.0;
        PlaneModel s = lvl;
        s.down[0] = sgn * std::cos(eps[k]);
        s.down[1] = std::sin(eps[k]);
        s.down[2] = 0.0;
        const double u[3] = {-s.down[1], s.down[0], 0.0};
        double px[2][2];
        const double ab[2][2] = {{5.0, 300.0}, {-7.0, 340.0}};
        for (int p = 0; p < 2; ++p) {
            double Wp[3];
            for (int i = 0; i < 3; ++i) Wp[i] = s.height_mm * s.down[i] + ab[p][0] * u[i] + (i == 2 ? ab[p][1] : 0.0);
            px[p][0] = s.cx + s.f * Wp[0] / Wp[2];
            px[p][1] = s.cy + s.f * Wp[1] / Wp[2];
        }
        double sX, sY;
        CHECK(holoscope::to_plane(s, px[0][0], px[0][1], &sX, &sY) && std::isfinite(sX) && std::isfinite(sY));
        const double len = holoscope::plane_distance(s, px[0][0], px[0][1], px[1][0], px[1][1]);
        CHECK(std::fabs(len - std::hypot(12.0, 40.0)) < 1e-9);
        std::printf("sideways down (%g, %g, 0): %.12f mm\n", s.down[0], s.down[1], len);
    }

    // down need not be a unit vector: 2.5 x down gives the same plane points (it scaled every distance by 0.4); a zero
    // down is a miss.
    PlaneModel longer = m, none = m;
    for (int i = 0; i < 3; ++i) {
        longer.down[i] = 2.5 * m.down[i];
        none.down[i] = 0.0;
    }
    double aX, aY, bX, bY;
    CHECK(holoscope::to_plane(m, 900.0, 700.0, &aX, &aY) && holoscope::to_plane(longer, 900.0, 700.0, &bX, &bY));
    CHECK(std::fabs(aX - bX) < 1e-9 && std::fabs(aY - bY) < 1e-9);
    CHECK(!holoscope::to_plane(none, 900.0, 700.0, &bX, &bY) && std::isnan(bX));
    return check::finish("test_measure");
}
