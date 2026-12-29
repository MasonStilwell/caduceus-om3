#!/usr/bin/env python3
"""Where the sensor has to go to keep stars still, for a camera on a fixed tripod.

Analysis only: nothing here has been compared with a real OM-3. The tests check it against astropy.

Conventions
  lat      degrees, north positive
  az       degrees from TRUE north, through east
  alt      degrees above the horizon (the camera's pitch)
  roll     degrees, the camera turned anticlockwise seen from behind it
  picture  x right, y up, in mm on the focal plane, as the finished upright picture shows it. The signs of the
           stabiliser's own axes are unknown until probe P2 measures them.
  rotation positive = the picture's stars turn anticlockwise

The lens is an ideal rectilinear one. A real lens's distortion, and refraction near the horizon, are left out.

  python3 astro/tools/startrack.py --lat 40 --az 180 --alt 30 --focal 12 --time 60
"""
import argparse
import math
from dataclasses import dataclass

import numpy as np

OMEGA = 7.2921159e-5                 # rad/s, the Earth's turn against the stars
SENSOR_MM = (17.4, 13.0)             # OM-3 specifications
PIXEL_MM = 17.4 / 5184


@dataclass(frozen=True)
class Pointing:
    lat: float
    az: float
    alt: float
    roll: float = 0.0

    def __post_init__(self):
        if not all(math.isfinite(v) for v in (self.lat, self.az, self.alt, self.roll)):
            raise ValueError('pointing values must be finite')
        if abs(self.lat) > 90 or abs(self.alt) > 90:
            raise ValueError('latitude and altitude must be within 90 degrees')


@dataclass(frozen=True)
class Motion:
    """Shift in mm and rotation in radians (or both per second)."""
    vx: float
    vy: float
    roll: float

    @property
    def x(self):
        return self.vx

    @property
    def y(self):
        return self.vy


@dataclass(frozen=True)
class Limits:
    """How far the sensor may go from centre (what P2 / P3 will measure), and the corner trail we accept."""
    x_mm: float
    y_mm: float
    roll_deg: float
    corner_px: float

    def __post_init__(self):
        if not all(v > 0 for v in (self.x_mm, self.y_mm, self.roll_deg, self.corner_px)):
            raise ValueError('limits must be positive')


@dataclass(frozen=True)
class Exposure:
    seconds: float
    reason: str                      # 'x', 'y', 'roll', 'corner' or 'cap'


def declination(lat, az, alt):
    """Declination of the frame centre, radians."""
    p, a, h = (math.radians(v) for v in (lat, az, alt))
    s = math.sin(p) * math.sin(h) + math.cos(p) * math.cos(h) * math.cos(a)
    return math.asin(max(-1.0, min(1.0, s)))


def _camera(point):
    """Rows: the picture's right, its top, the view direction, in east / north / up."""
    a, h, r = (math.radians(v) for v in (point.az, point.alt, point.roll))
    look = np.array([math.sin(a) * math.cos(h), math.cos(a) * math.cos(h), math.sin(h)])
    level = np.array([math.cos(a), -math.sin(a), 0.0])
    up = np.cross(level, look)
    return np.array([math.cos(r) * level + math.sin(r) * up, math.cos(r) * up - math.sin(r) * level, look])


def _cross_matrix(v):
    return np.array([[0, -v[2], v[1]], [v[2], 0, -v[0]], [-v[1], v[0], 0]])


def _pole_in_camera(point):
    p = math.radians(point.lat)
    return _camera(point) @ np.array([0.0, math.cos(p), math.sin(p)])


def _sky_turn(point, t):
    """Turns a star's direction in camera axes at time 0 into the one at t seconds: -OMEGA t about the pole."""
    # the camera's rows (right, top, look) are left-handed, so the turn's sign flips against east / north / up
    k, ang = _cross_matrix(_pole_in_camera(point)), OMEGA * t
    return np.eye(3) + math.sin(ang) * k + (1 - math.cos(ang)) * (k @ k)


def _check_focal(f):
    if not (math.isfinite(f) and f > 0):
        raise ValueError('focal length must be positive')


def rates(point, f):
    """The centre's drift (mm/s) and the picture's rotation (rad/s) as the exposure starts."""
    _check_focal(f)
    w = _cross_matrix(_pole_in_camera(point)) * OMEGA
    return Motion(f * w[0, 2], f * w[1, 2], w[1, 0])


def sensor_path(point, f, t):
    """Shift and rotation from the start position that keep the centre star, and the sky round it, still at t."""
    _check_focal(f)
    r = _sky_turn(point, t)
    if r[2, 2] <= 0:
        raise ValueError('the centre star has left the view')
    x, y = r[0, 2] / r[2, 2], r[1, 2] / r[2, 2]
    # the rotation part of the picture's local change at the centre
    j = (r[:2, :2] - np.outer([x, y], r[2, :2])) / r[2, 2]
    return Motion(f * x, f * y, math.atan2(j[1, 0] - j[0, 1], j[0, 0] + j[1, 1]))


def frame_path(point, f, t):
    """The shift and rotation that leave the least over the whole frame at t. The centre star trails a little so
    that the corners trail less. Least squares over a 13 x 9 grid."""
    _check_focal(f)
    grid = np.array([(x, y) for x in np.linspace(-SENSOR_MM[0] / 2, SENSOR_MM[0] / 2, 13)
                     for y in np.linspace(-SENSOR_MM[1] / 2, SENSOR_MM[1] / 2, 9)])
    to = np.array([_moved_mm(point, f, t, x, y) for x, y in grid])
    # the grid is centred on 0, so the best shift is the mean of where it went
    h = grid.T @ (to - to.mean(0))
    return Motion(*to.mean(0), math.atan2(h[0, 1] - h[1, 0], h[0, 0] + h[1, 1]))


def corners_mm():
    w, h = SENSOR_MM[0] / 2, SENSOR_MM[1] / 2
    return [(-w, -h), (-w, h), (w, -h), (w, h)]


def _moved_mm(point, f, t, x, y):
    d = _sky_turn(point, t) @ np.array([x, y, f], float)
    return d[:2] * f / d[2]


def star_shift_px(point, f, t, x, y):
    """How far the star at (x, y) mm moves in t seconds without tracking, in pixels."""
    _check_focal(f)
    return tuple((_moved_mm(point, f, t, x, y) - (x, y)) / PIXEL_MM)


def residual_px(point, f, t, places, path=sensor_path):
    """What is left at each place after the sensor followed the path (sensor_path or frame_path), in pixels."""
    p = path(point, f, t)
    c, s = math.cos(p.roll), math.sin(p.roll)
    out = []
    for x, y in places:
        carried = np.array([c * x - s * y + p.x, s * x + c * y + p.y])
        out.append(float(np.hypot(*(_moved_mm(point, f, t, x, y) - carried))) / PIXEL_MM)
    return out


def corner_residual_px(point, f, t, path=sensor_path):
    return max(residual_px(point, f, t, corners_mm(), path))


def error_trail_px(true, f_true, entered, f_entered, t):
    """Trail left at the frame centre when the tracker was given wrong inputs, in pixels."""
    a, b = sensor_path(true, f_true, t), sensor_path(entered, f_entered, t)
    return math.hypot(a.x - b.x, a.y - b.y) / PIXEL_MM


def max_exposure(point, f, limits, cap_s=300, step_s=0.1):
    """The longest exposure whose whole path stays inside the limits, starting from centre."""
    _check_focal(f)
    for i in range(1, int(round(cap_s / step_s)) + 1):
        t = i * step_s
        p = sensor_path(point, f, t)
        for over, why in ((abs(p.x) > limits.x_mm, 'x'), (abs(p.y) > limits.y_mm, 'y'),
                          (abs(p.roll) > math.radians(limits.roll_deg), 'roll'),
                          (corner_residual_px(point, f, t) > limits.corner_px, 'corner')):
            if over:
                return Exposure((i - 1) * step_s, why)
    return Exposure(cap_s, 'cap')


def main():
    ap = argparse.ArgumentParser(description='Sensor motion for one tracked exposure (analysis only).')
    for name in ('lat', 'az', 'alt', 'focal'):
        ap.add_argument('--' + name, type=float, required=True)
    ap.add_argument('--roll', type=float, default=0.0)
    ap.add_argument('--time', type=float, default=60.0)
    a = ap.parse_args()
    point = Pointing(a.lat, a.az, a.alt, a.roll)
    r, p = rates(point, a.focal), sensor_path(point, a.focal, a.time)
    print(f'declination of the centre  {math.degrees(declination(a.lat, a.az, a.alt)):8.2f} degrees')
    print(f'rate      x {r.vx * 1000:8.3f} um/s   y {r.vy * 1000:8.3f} um/s   '
          f'rotation {math.degrees(r.roll) * 3600:7.2f} arcsec/s')
    print(f'{a.time:g} s     x {p.x * 1000:8.1f} um     y {p.y * 1000:8.1f} um     rotation {math.degrees(p.roll):7.4f} degrees')
    centre = math.hypot(*star_shift_px(point, a.focal, a.time, 0, 0))
    print(f'untracked centre trail     {centre:8.1f} px')
    print(f'following the centre star  {corner_residual_px(point, a.focal, a.time):8.1f} px left in the worst corner')
    centre = residual_px(point, a.focal, a.time, [(0, 0)], frame_path)[0]
    print(f'best fit over the frame    {corner_residual_px(point, a.focal, a.time, frame_path):8.1f} px left in the worst '
          f'corner, {centre:.1f} px in the centre')


if __name__ == '__main__':
    main()
