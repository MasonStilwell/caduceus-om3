"""P2 / P3 photo measurements (astro/tools/measure.py) on synthetic pictures with known answers.

Run: ~/om3-work/astro-venv/bin/python -m unittest discover -s astro/test -v
"""
import math
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np
from scipy.ndimage import gaussian_filter, map_coordinates

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
import measure as ms  # noqa: E402

H, W = 480, 640


def scene(seed=1, h=H, w=W):
    """A detailed fixed target: smoothed noise at two scales."""
    r = np.random.default_rng(seed)
    a = gaussian_filter(r.normal(size=(h, w)), 2.0) * 6 + gaussian_filter(r.normal(size=(h, w)), 8.0) * 20
    return 1000 + 200 * a


def moved(img, dx, dy, rot):
    """The picture after its content moved dx right, dy up (pixels) and turned rot anticlockwise about the centre."""
    h, w = img.shape
    yy, xx = np.mgrid[0:h, 0:w].astype(float)
    x, y = xx - (w - 1) / 2 - dx, (h - 1) / 2 - yy - dy
    c, s = math.cos(rot), math.sin(rot)
    sx, sy = c * x + s * y, -s * x + c * y
    return map_coordinates(img, [(h - 1) / 2 - sy, sx + (w - 1) / 2], order=3, mode='reflect')


def noisy(img, seed=5, sigma=8):
    return img + np.random.default_rng(seed).normal(0, sigma, img.shape)


def dots(places, h=H, w=W, flux=60000.0, width=1.6):
    """Spots at picture coordinates (pixels from the centre, y up)."""
    img = np.full((h, w), 100.0)
    yy, xx = np.mgrid[0:h, 0:w].astype(float)
    for x, y in places:
        px, py = x + (w - 1) / 2, (h - 1) / 2 - y
        img += flux / (2 * math.pi * width ** 2) * np.exp(-((xx - px) ** 2 + (yy - py) ** 2) / (2 * width ** 2))
    return img


ROWS, COLS = 4, 8
GRID = [(-245 + 70 * c, 150 - 100 * r) for r in range(ROWS) for c in range(COLS)]       # reading order


def clock_run(path, times, seed=9):
    """One exposure: dot i shows only at times[i], where the picture is then."""
    out = []
    for (x, y), t in zip(GRID, times):
        dx, dy, rot = path(t)
        c, s = math.cos(rot), math.sin(rot)
        out.append((c * x - s * y + dx, s * x + c * y + dy))
    return noisy(dots(out), seed, 4)


class Register(unittest.TestCase):
    def test_shift_direction_and_size(self):
        ref = scene()
        m = ms.register(noisy(ref, 1), noisy(moved(ref, 3.4, -1.7, 0), 2))
        self.assertAlmostEqual(m.x, 3.4, delta=0.05)
        self.assertAlmostEqual(m.y, -1.7, delta=0.05)
        self.assertAlmostEqual(m.roll, 0, delta=2e-4)

    def test_rotation_direction_and_size(self):
        ref = scene()
        m = ms.register(noisy(ref, 1), noisy(moved(ref, 0.6, 0.2, math.radians(0.25)), 2))
        self.assertAlmostEqual(math.degrees(m.roll), 0.25, delta=0.01)
        self.assertAlmostEqual(m.x, 0.6, delta=0.05)

    def test_the_stated_uncertainty_covers_the_error(self):
        ref, inside = scene(3), 0
        for k in range(20):
            dx, dy = 0.37 * k - 3, 2 - 0.21 * k
            m = ms.register(noisy(ref, 10 + k, 30), noisy(moved(ref, dx, dy, 0), 50 + k, 30))
            inside += abs(m.x - dx) < 3 * m.sigma_xy and abs(m.y - dy) < 3 * m.sigma_xy
            self.assertLess(m.sigma_xy, 0.2)
        self.assertGreaterEqual(inside, 17)

    def test_a_featureless_target_is_refused(self):
        flat = np.full((H, W), 1000.0)
        with self.assertRaises(ms.Unmeasurable):
            ms.register(noisy(flat, 1), noisy(flat, 2))

    def test_different_scenes_are_refused(self):
        with self.assertRaises(ms.Unmeasurable):
            ms.register(scene(1), scene(2))

    def test_sizes_must_match(self):
        with self.assertRaises(ValueError):
            ms.register(scene(), scene()[:-2])


class ClockGrid(unittest.TestCase):
    times = ms.irregular_times(30, ROWS * COLS, seed=4)

    def test_spots_are_found_to_a_twentieth_of_a_pixel(self):
        got = ms.grid_order(ms.find_spots(noisy(dots(GRID), 3, 4)), ROWS, COLS)
        self.assertLess(np.abs(got - np.array(GRID)).max(), 0.05)

    def test_a_missing_dot_is_refused(self):
        with self.assertRaises(ms.Unmeasurable):
            ms.track(noisy(dots(GRID)), noisy(dots(GRID[:-1])), ROWS, COLS, self.times)

    def test_track_gives_position_against_time(self):
        path = lambda t: (0.3 * t, -0.1 * t, 0)
        s = ms.track(noisy(dots(GRID), 1, 4), clock_run(path, self.times), ROWS, COLS, self.times)
        self.assertEqual(len(s), len(self.times))
        self.assertEqual([p.t for p in s], sorted(self.times))
        for p in s:
            self.assertAlmostEqual(p.x, 0.3 * p.t, delta=0.1)
            self.assertAlmostEqual(p.y, -0.1 * p.t, delta=0.1)

    def test_dots_lit_in_pairs_give_rotation(self):
        half = ms.irregular_times(30, ROWS * COLS // 2, seed=4)
        times = [half[min(i, ROWS * COLS - 1 - i)] for i in range(ROWS * COLS)]          # opposite dots together
        path = lambda t: (0.2 * t, 0, math.radians(0.01) * t)
        s = ms.track(noisy(dots(GRID), 1, 4), clock_run(path, times), ROWS, COLS, times)
        self.assertEqual(len(s), len(half))
        self.assertAlmostEqual(math.degrees(s[-1].roll), 0.01 * s[-1].t, delta=0.03)

    def test_irregular_times_cover_the_run_without_a_fixed_rhythm(self):
        t = ms.irregular_times(30, 40, seed=1)
        gaps = np.diff(t)
        self.assertTrue(0 <= t[0] and t[-1] <= 30 and (gaps > 0).all())
        self.assertGreater(gaps.std() / gaps.mean(), 0.2)
        self.assertLess(gaps.max(), 3 * 30 / 40)


class Judge(unittest.TestCase):
    times = ms.irregular_times(30, ROWS * COLS, seed=4)
    want = staticmethod(lambda t: (0.5 * t, 0.0))

    def judged(self, path, **kw):
        s = ms.track(noisy(dots(GRID), 1, 4), clock_run(path, self.times), ROWS, COLS, self.times)
        return ms.judge(s, self.want, 30, **{'tolerance_px': 0.5, 'max_gap_s': 3, **kw})

    def test_smooth_motion_passes(self):
        r = self.judged(lambda t: (0.5 * t, 0, 0))
        self.assertEqual(r.verdict, 'pass', r)
        self.assertAlmostEqual(r.scale, 1, delta=0.02)

    def test_steps_with_the_same_ends_fail(self):
        r = self.judged(lambda t: (3.0 * math.floor(t / 6 + 0.5), 0, 0))
        self.assertEqual(r.verdict, 'fail', r)
        self.assertIn('smooth', r.reason)

    def test_the_wrong_direction_fails(self):
        r = self.judged(lambda t: (-0.5 * t, 0, 0))
        self.assertEqual(r.verdict, 'fail')
        self.assertIn('direction', r.reason)

    def test_sideways_motion_fails(self):
        r = self.judged(lambda t: (0.5 * t, 0.15 * t, 0))
        self.assertEqual(r.verdict, 'fail')

    def test_a_fifteen_percent_shortfall_fails(self):
        r = self.judged(lambda t: (0.425 * t, 0, 0))
        self.assertEqual(r.verdict, 'fail')
        self.assertIn('displacement', r.reason)

    def test_a_sensor_that_stops_half_way_fails(self):
        r = self.judged(lambda t: (0.5 * min(t, 15), 0, 0))
        self.assertEqual(r.verdict, 'fail')

    def test_no_motion_fails(self):
        self.assertEqual(self.judged(lambda t: (0, 0, 0)).verdict, 'fail')

    def test_too_few_samples_is_inconclusive_not_a_pass(self):
        self.assertEqual(self.judged(lambda t: (0.5 * t, 0, 0), max_gap_s=0.5).verdict, 'inconclusive')

    def test_a_tolerance_below_the_measuring_error_is_inconclusive(self):
        self.assertEqual(self.judged(lambda t: (0.5 * t, 0, 0), tolerance_px=0.005).verdict, 'inconclusive')


class Load(unittest.TestCase):
    def test_bayer_green_keeps_full_size_coordinates(self):
        mosaic = np.zeros((8, 8))
        mosaic[0::2, 1::2] = 10                  # RGGB: the two greens
        mosaic[1::2, 0::2] = 30
        img, scale = ms.bin_bayer(mosaic)
        self.assertEqual((img.shape, scale), ((4, 4), 2))
        self.assertTrue((img == 20).all())

    def test_a_saved_picture_loads(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / 'a.npy'
            np.save(p, scene())
            img, scale = ms.load(p)
            self.assertEqual((img.shape, scale), ((H, W), 1))


if __name__ == '__main__':
    unittest.main()
