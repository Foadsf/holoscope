// SPDX-License-Identifier: Apache-2.0
// Object-plane measurement: image points -> millimetres on a plane whose normal is gravity (docs/MEASURE.md).
//
// A phone held over a specimen is rarely parallel to it: on the test phone a 16 degree tilt changed the scale by
// 25 % across the field. The accelerometer gives the direction of gravity in the camera frame; with the focal length
// in pixels and a small radial distortion, every pixel maps to a point on the horizontal object plane, known up to
// the plane's distance H along gravity, which one truth length (or the focus calibration) fixes.
#pragma once

#include <cstddef>

namespace holoscope {

struct PlaneModel {
  double k1 = 0.0, k2 = 0.0;  // radial distortion, inverse form, r normalised by `norm`
  double cx = 0.0, cy = 0.0;  // distortion centre and principal point, px
  double norm = 1.0;          // half the image diagonal, px
  double f = 1.0;             // focal length, px
  double down[3] = {0.0, 0.0, 1.0};  // unit gravity direction in the camera frame (x right, y down, z forward)
  double height_mm = 1.0;     // distance from the camera centre to the plane along gravity
};

// Undistorted image point.
void undistort(const PlaneModel& m, double x, double y, double* xu, double* yu);

// Plane coordinates in mm (axes: the image x axis and y axis projected onto the plane). Returns false (and NaN)
// when the ray does not meet the plane in front of the camera.
bool to_plane(const PlaneModel& m, double x, double y, double* X, double* Y);

// Distance in mm between two image points on the plane; NaN when either misses it.
double plane_distance(const PlaneModel& m, double x0, double y0, double x1, double y1);

// Object size of one pixel at an image point, mm per px, along the image x and y axes (finite difference).
void local_mm_per_px(const PlaneModel& m, double x, double y, double* sx, double* sy);

// Unit gravity direction in the camera frame from an accelerometer reading (device frame, the reaction to gravity,
// so it points up when the phone lies still) and the camera's SENSOR_ORIENTATION. back: true for a back camera.
// Returns false for a zero reading.
bool camera_down(int sensor_orientation_deg, bool back, const double accel_device[3], double down_cam[3]);

// Tilt of the optical axis from the plane normal, degrees.
double tilt_deg(const double down_cam[3]);

}  // namespace holoscope
