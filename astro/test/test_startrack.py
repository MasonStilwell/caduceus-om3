"""Star-motion maths (astro/tools/startrack.py), checked against closed forms, the spec's table and astropy.

Run: ~/om3-work/astro-venv/bin/python -m unittest discover -s astro/test -v
"""
import math
import sys
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
import startrack as st  # noqa: E402

try:
    import astropy.units as u
    from astropy.coordinates import AltAz, CIRS, EarthLocation, SkyCoord
    from astropy.time import Time
    from astropy.utils import iers
    iers.conf.auto_download = False
    ASTROPY = True
except ImportError:
    ASTROPY = False

ARCSEC = math.pi / 180 / 3600


class Rates(unittest.TestCase):
    def test_declination_of_the_frame_centre(self):
        self.assertAlmostEqual(math.degrees(st.declination(40, 0, 40)), 90, places=4)       # the pole
        self.assertAlmostEqual(math.degrees(st.declination(40, 180, 50)), 0, places=9)      # the equator, due south
        self.assertAlmostEqual(math.degrees(st.declination(-33, 180, 33)), -90, places=4)   # the southern pole

    def test_centre_drift_is_f_omega_cos_declination(self):
        for lat, az, alt in ((40, 180, 30), (40, 90, 45), (-33, 20, 70), (65, 300, 10)):
            r = st.rates(st.Pointing(lat, az, alt), 25)
            want = 25 * st.OMEGA * math.cos(st.declination(lat, az, alt))
            self.assertAlmostEqual(math.hypot(r.vx, r.vy), want, delta=want * 1e-9)

    def test_picture_rotation_is_omega_sin_declination(self):
        for lat, az, alt in ((40, 180, 30), (40, 0, 40), (-33, 180, 33), (40, 90, 85), (65, 300, 10)):
            r = st.rates(st.Pointing(lat, az, alt), 25)
            self.assertAlmostEqual(r.roll, st.OMEGA * math.sin(st.declination(lat, az, alt)), delta=1e-13)

    def test_near_the_zenith_the_alt_az_mount_formula_is_wrong(self):
        # spec: 10.6 arcsec/s for a fixed camera, against 132 for a mount that re-points
        r = st.rates(st.Pointing(40, 0, 85), 25).roll / ARCSEC
        self.assertAlmostEqual(abs(r), 10.6, delta=0.15)

    def test_facing_south_stars_move_right_and_facing_north_low_stars_move_right_too(self):
        self.assertGreater(st.rates(st.Pointing(40, 180, 30), 25).vx, 0)       # east (left) to west (right)
        self.assertGreater(st.rates(st.Pointing(40, 0, 10), 25).vx, 0)         # under the pole: west to east
        self.assertLess(st.rates(st.Pointing(40, 0, 80), 25).vx, 0)            # over the pole: east to west

    def test_facing_east_stars_rise_and_facing_west_they_set(self):
        self.assertGreater(st.rates(st.Pointing(40, 90, 20), 25).vy, 0)
        self.assertLess(st.rates(st.Pointing(40, 270, 20), 25).vy, 0)

    def test_stars_turn_anticlockwise_round_the_north_pole(self):
        self.assertGreater(st.rates(st.Pointing(40, 0, 40), 25).roll, 0)
        self.assertLess(st.rates(st.Pointing(-33, 180, 33), 25).roll, 0)

    def test_camera_roll_turns_the_drift_and_leaves_the_rotation(self):
        a = st.rates(st.Pointing(40, 180, 30, 0), 25)
        b = st.rates(st.Pointing(40, 180, 30, 90), 25)      # camera turned 90 degrees anticlockwise, seen from behind
        self.assertAlmostEqual(b.vx, a.vy, places=12)
        self.assertAlmostEqual(b.vy, -a.vx, places=12)
        self.assertAlmostEqual(a.roll, b.roll, places=15)


class Path_(unittest.TestCase):
    def test_path_starts_at_rest_position(self):
        p = st.sensor_path(st.Pointing(40, 180, 30), 25, 0)
        self.assertEqual((p.x, p.y, p.roll), (0, 0, 0))

    def test_path_slope_at_zero_matches_the_rates(self):
        point = st.Pointing(52, 130, 40, 7)
        r, p = st.rates(point, 12), st.sensor_path(point, 12, 0.01)
        for got, want in ((p.x, r.vx), (p.y, r.vy), (p.roll, r.roll)):
            self.assertAlmostEqual(got / 0.01, want, delta=abs(want) * 1e-5 + 1e-13)

    def test_equator_star_at_25_mm_moves_0_22_mm_in_120_s(self):
        p = st.sensor_path(st.Pointing(40, 180, 50), 25, 120)
        self.assertAlmostEqual(math.hypot(p.x, p.y), 0.2188, delta=0.0005)
        self.assertAlmostEqual(math.hypot(p.x, p.y) / st.PIXEL_MM, 65, delta=0.6)


class Residual(unittest.TestCase):
    def test_spec_table(self):
        # spec, Prior art: latitude 40, south, 30 degrees up; whole-frame best fit, corner residual in pixels
        for f, t, want in ((8, 60, 11.3), (8, 120, 22.8), (25, 60, 3.6), (25, 120, 7.4)):
            got = st.corner_residual_px(st.Pointing(40, 180, 30), f, t, st.frame_path)
            self.assertAlmostEqual(got, want, delta=want * 0.03, msg=f'{f} mm {t} s: {got:.2f}')

    def test_tracking_the_centre_costs_the_corners_more_than_the_frame_fit(self):
        point = st.Pointing(40, 180, 30)
        for f, t, want in ((8, 60, 14.6), (8, 120, 29.4), (25, 60, 4.7), (25, 120, 9.5)):
            got = st.corner_residual_px(point, f, t)
            self.assertAlmostEqual(got, want, delta=want * 0.02)
            self.assertGreater(got, st.corner_residual_px(point, f, t, st.frame_path))

    def test_the_frame_fit_lets_the_centre_trail(self):
        got = st.residual_px(st.Pointing(40, 180, 30), 8, 120, [(0, 0)], st.frame_path)[0]
        self.assertAlmostEqual(got, 9.0, delta=0.4)

    def test_frame_path_starts_at_rest_position(self):
        p = st.frame_path(st.Pointing(40, 180, 30), 8, 0)
        for v in (p.x, p.y, p.roll):
            self.assertAlmostEqual(v, 0, places=12)

    def test_corners_at_8_mm_move_faster_than_the_centre(self):
        def ratio(roll):
            point = st.Pointing(40, 180, 30, roll)
            centre = np.hypot(*st.star_shift_px(point, 8, 1, 0, 0))
            return max(np.hypot(*st.star_shift_px(point, 8, 1, x, y)) for x, y in st.corners_mm()) / centre
        self.assertAlmostEqual(ratio(0), 2.53, delta=0.02)
        self.assertAlmostEqual(max(ratio(r) for r in range(0, 180, 3)), 2.89, delta=0.01)

    def test_centre_has_no_residual(self):
        got = st.residual_px(st.Pointing(40, 180, 30), 8, 120, [(0, 0)])
        self.assertLess(got[0], 1e-6)

    def test_at_the_pole_shift_and_roll_track_exactly(self):
        self.assertLess(st.corner_residual_px(st.Pointing(40, 0, 40), 8, 120), 1e-6)

    def test_tracking_beats_no_tracking_at_the_corners(self):
        point = st.Pointing(40, 180, 30)
        still = max(np.hypot(*st.star_shift_px(point, 25, 120, x, y)) for x, y in st.corners_mm())
        self.assertLess(st.corner_residual_px(point, 25, 120), still / 4)


class MaxExposure(unittest.TestCase):
    south = st.Pointing(40, 180, 50)

    def test_shift_limit(self):
        # 25 mm on the equator: 0.001823 mm/s
        r = st.max_exposure(self.south, 25, st.Limits(x_mm=0.1, y_mm=0.1, roll_deg=1, corner_px=1e9))
        self.assertAlmostEqual(r.seconds, 0.1 / (25 * st.OMEGA), delta=0.2)
        self.assertEqual(r.reason, 'x')

    def test_roll_limit(self):
        r = st.max_exposure(st.Pointing(40, 0, 40), 25, st.Limits(1, 1, roll_deg=0.1, corner_px=1e9))
        self.assertAlmostEqual(r.seconds, math.radians(0.1) / st.OMEGA, delta=0.2)
        self.assertEqual(r.reason, 'roll')

    def test_corner_limit(self):
        point = st.Pointing(40, 180, 30)
        r = st.max_exposure(point, 8, st.Limits(10, 10, 10, corner_px=5))
        self.assertEqual(r.reason, 'corner')
        self.assertLessEqual(st.corner_residual_px(point, 8, r.seconds), 5)
        self.assertGreater(st.corner_residual_px(point, 8, r.seconds + 1), 5)

    def test_the_shutter_time_cap(self):
        r = st.max_exposure(self.south, 8, st.Limits(10, 10, 10, corner_px=1e9), cap_s=120)
        self.assertEqual((r.seconds, r.reason), (120, 'cap'))

    def test_bad_inputs_are_refused(self):
        for bad in (dict(lat=91, az=0, alt=0), dict(lat=0, az=0, alt=-91), dict(lat=float('nan'), az=0, alt=0)):
            with self.assertRaises(ValueError):
                st.Pointing(**bad)
        with self.assertRaises(ValueError):
            st.max_exposure(self.south, 0, st.Limits(1, 1, 1, 1))
        with self.assertRaises(ValueError):
            st.Limits(-1, 1, 1, 1)


class InputErrors(unittest.TestCase):
    def test_ten_percent_focal_length_error_leaves_6_5_px(self):
        true = st.Pointing(40, 180, 50)
        self.assertAlmostEqual(st.error_trail_px(true, 25, true, 27.5, 120), 6.5, delta=0.2)

    def test_no_error_leaves_no_trail(self):
        true = st.Pointing(40, 200, 35, 3)
        self.assertLess(st.error_trail_px(true, 25, true, 25, 120), 1e-6)

    def test_azimuth_error_costs_more_than_no_error(self):
        true = st.Pointing(40, 180, 30)
        self.assertGreater(st.error_trail_px(true, 25, st.Pointing(40, 185, 30), 25, 120), 1)


@unittest.skipUnless(ASTROPY, 'astropy not installed')
class Astropy(unittest.TestCase):
    """The same sky through astropy's own horizon transform: no code shared with startrack."""

    def star_px(self, point, f, t, x_mm, y_mm):
        site = EarthLocation(lat=point.lat * u.deg, lon=0 * u.deg, height=0 * u.m)
        t0 = Time('2027-03-20T00:00:00', scale='utc')
        unit = lambda v: v / np.linalg.norm(v)

        def enu(aa):
            az, alt = aa.az.rad, aa.alt.rad
            return np.array([math.sin(az) * math.cos(alt), math.cos(az) * math.cos(alt), math.sin(alt)])

        a, h, r = (math.radians(v) for v in (point.az, point.alt, point.roll))
        look = np.array([math.sin(a) * math.cos(h), math.cos(a) * math.cos(h), math.sin(h)])
        level = np.array([math.cos(a), -math.sin(a), 0.0])
        up = np.cross(level, look)
        right = math.cos(r) * level + math.sin(r) * up
        top = np.cross(right, look)
        d0 = unit(look * f + right * x_mm + top * y_mm)
        aa0 = SkyCoord(az=math.atan2(d0[0], d0[1]) * u.rad, alt=math.asin(d0[2]) * u.rad,
                       frame=AltAz(obstime=t0, location=site))
        star = aa0.transform_to(CIRS(obstime=t0, location=site))
        t1 = t0 + t * u.s
        moved = SkyCoord(ra=star.ra, dec=star.dec, frame=CIRS(obstime=t1, location=site)).transform_to(
            AltAz(obstime=t1, location=site))
        d1 = enu(moved)
        k = f / d1.dot(look)
        return ((d1.dot(right) * k - x_mm) / st.PIXEL_MM, (d1.dot(top) * k - y_mm) / st.PIXEL_MM)

    def test_star_positions_agree_across_the_sky(self):
        cases = [(40, 180, 30, 0), (40, 0, 40, 0), (40, 0, 85, 0), (40, 90, 88, 10), (-33, 180, 33, 0),
                 (-33, 20, 60, -5), (65, 300, 12, 90), (0, 90, 45, 0), (51.5, 135, 25, 3)]
        for c in cases:
            point = st.Pointing(*c)
            for f in (8, 25):
                for x, y in [(0, 0)] + st.corners_mm():
                    want = self.star_px(point, f, 120, x, y)
                    got = st.star_shift_px(point, f, 120, x, y)
                    self.assertAlmostEqual(got[0], want[0], delta=0.05, msg=f'{c} {f} mm {x, y}')
                    self.assertAlmostEqual(got[1], want[1], delta=0.05, msg=f'{c} {f} mm {x, y}')


if __name__ == '__main__':
    unittest.main()
