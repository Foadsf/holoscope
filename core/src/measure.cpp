// SPDX-License-Identifier: Apache-2.0
#include "holoscope/measure.hpp"

#include <cmath>
#include <limits>

namespace holoscope {
namespace {

constexpr double kNaN = std::numeric_limits<double>::quiet_NaN();
constexpr double kPi = 3.14159265358979323846;

double dot(const double a[3], const double b[3]) { return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]; }

// Plane axes (d a unit vector): e1 = the camera x axis with its gravity component removed, e2 = down x e1. Level
// camera: e1 = x, e2 = y, so plane and image axes agree. With gravity along x (the camera on its side) x has nothing
// left (it divided by 0: NaN coordinates for a hit; issue #91): e2 is then the camera y axis with its gravity
// component removed, and e1 = e2 x down, so that e2 = down x e1 still holds.
void plane_axes(const double d[3], double e1[3], double e2[3]) {
  e1[0] = 1.0 - d[0] * d[0];
  e1[1] = -d[0] * d[1];
  e1[2] = -d[0] * d[2];
  const double n = std::sqrt(dot(e1, e1));
  if (n > 1e-6) {
    for (int i = 0; i < 3; ++i) e1[i] /= n;
    e2[0] = d[1] * e1[2] - d[2] * e1[1];
    e2[1] = d[2] * e1[0] - d[0] * e1[2];
    e2[2] = d[0] * e1[1] - d[1] * e1[0];
    return;
  }
  e2[0] = -d[1] * d[0];
  e2[1] = 1.0 - d[1] * d[1];
  e2[2] = -d[1] * d[2];
  const double m = std::sqrt(dot(e2, e2));  // ~1: d is within 1e-6 of the x axis
  for (int i = 0; i < 3; ++i) e2[i] /= m;
  e1[0] = e2[1] * d[2] - e2[2] * d[1];
  e1[1] = e2[2] * d[0] - e2[0] * d[2];
  e1[2] = e2[0] * d[1] - e2[1] * d[0];
}

}  // namespace

void undistort(const PlaneModel& m, double x, double y, double* xu, double* yu) {
  const double dx = x - m.cx, dy = y - m.cy;
  const double r2 = (dx * dx + dy * dy) / (m.norm * m.norm);
  const double s = 1.0 + m.k1 * r2 + m.k2 * r2 * r2;
  *xu = m.cx + dx * s;
  *yu = m.cy + dy * s;
}

bool to_plane(const PlaneModel& m, double x, double y, double* X, double* Y) {
  double xu, yu;
  undistort(m, x, y, &xu, &yu);
  const double r[3] = {(xu - m.cx) / m.f, (yu - m.cy) / m.f, 1.0};
  // down as a unit vector: a longer one scaled every distance by 1 / |down| (issue #91); zero or NaN is a miss.
  const double dn = std::sqrt(dot(m.down, m.down));
  const double d[3] = {m.down[0] / dn, m.down[1] / dn, m.down[2] / dn};
  const double rd = dot(r, d);
  if (!(dn > 0) || !std::isfinite(dn) || !(rd > 1e-9)) {
    *X = *Y = kNaN;
    return false;
  }
  double e1[3], e2[3];
  plane_axes(d, e1, e2);
  const double t = m.height_mm / rd;
  *X = t * dot(r, e1);
  *Y = t * dot(r, e2);
  return true;
}

double plane_distance(const PlaneModel& m, double x0, double y0, double x1, double y1) {
  double a0, b0, a1, b1;
  if (!to_plane(m, x0, y0, &a0, &b0) || !to_plane(m, x1, y1, &a1, &b1)) return kNaN;
  return std::hypot(a1 - a0, b1 - b0);
}

void local_mm_per_px(const PlaneModel& m, double x, double y, double* sx, double* sy) {
  *sx = 0.5 * plane_distance(m, x - 1.0, y, x + 1.0, y);
  *sy = 0.5 * plane_distance(m, x, y - 1.0, x, y + 1.0);
}

bool camera_down(int sensor_orientation_deg, bool back, const double a[3], double d[3]) {
  const double n = std::sqrt(dot(a, a));
  if (!(n > 0.0)) return false;
  const double down_dev[3] = {-a[0] / n, -a[1] / n, -a[2] / n};
  // Camera axes in the device frame (x right, y up, z out of the screen in the natural orientation). The image's
  // y axis (down) turned clockwise by SENSOR_ORIENTATION; z along the lens; x = y cross z (right-handed).
  const double th = sensor_orientation_deg * kPi / 180.0;
  const double c = std::cos(th), s = std::sin(th);
  const double cam_y[3] = {-s, -c, 0.0};  // (0, -1) turned clockwise by th: (x c + y s, -x s + y c)
  const double cam_z[3] = {0.0, 0.0, back ? -1.0 : 1.0};
  const double cam_x[3] = {cam_y[1] * cam_z[2] - cam_y[2] * cam_z[1], cam_y[2] * cam_z[0] - cam_y[0] * cam_z[2],
                           cam_y[0] * cam_z[1] - cam_y[1] * cam_z[0]};
  d[0] = dot(cam_x, down_dev);
  d[1] = dot(cam_y, down_dev);
  d[2] = dot(cam_z, down_dev);
  return true;
}

double tilt_deg(const double d[3]) {
  const double c = d[2] / std::sqrt(dot(d, d));
  return std::acos(c > 1.0 ? 1.0 : (c < -1.0 ? -1.0 : c)) * 180.0 / kPi;
}

}  // namespace holoscope
