#!/usr/bin/env python3
"""Measure the sensor's motion from probe photos (P2 and P3).

Tested on synthetic pictures only. It has not seen a real OM-3 file yet: try it on the stock reference frames first.

P2, a fixed detailed target, one frame at centre and one with the offset:
  python3 measure.py offset CENTRE.ORF OFFSET.ORF

P3, a clock grid: ROWS x COLS small lights (or dots on a screen in the dark), each lit once, at its own known time,
during one exposure. A frame with every dot lit and the sensor at centre comes first. Dot i, in reading order, is lit
at times[i] seconds after the exposure starts. Two dots lit together also give the rotation.
  python3 measure.py times --rows 4 --cols 8 --seconds 30 > times.json
  python3 measure.py track ALL_LIT.ORF RUN.ORF --rows 4 --cols 8 --times times.json --rate-x 0.5 --rate-y 0 \
      --seconds 30 --tolerance 0.5 --max-gap 3

Positions are pixels from the frame centre, x right, y up. Rotation is anticlockwise. As in startrack.py, they describe
how the picture moved, not the stabiliser's own axes.
"""
import argparse
import json
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import numpy as np
from scipy.ndimage import gaussian_filter, label, map_coordinates


class Unmeasurable(Exception):
    """The pictures do not hold a trustworthy answer. Never treat this as a pass."""


@dataclass(frozen=True)
class Offset:
    x: float
    y: float
    roll: float
    sigma_xy: float
    sigma_roll: float


@dataclass(frozen=True)
class Sample:
    t: float
    x: float
    y: float
    roll: Optional[float]            # None when only one dot was lit
    sigma: float


@dataclass(frozen=True)
class Verdict:
    verdict: str                     # 'pass', 'fail' or 'inconclusive'
    reason: str
    scale: float = math.nan          # measured motion / commanded motion
    worst_px: float = math.nan       # largest departure from smooth motion
    sigma_px: float = math.nan


# ---- pictures

def bin_bayer(mosaic):
    """The mean of the two greens of each 2 x 2 cell (RGGB or BGGR), and the scale back to full-size pixels."""
    m = np.asarray(mosaic, float)
    m = m[:m.shape[0] // 2 * 2, :m.shape[1] // 2 * 2]
    return (m[0::2, 1::2] + m[1::2, 0::2]) / 2, 2


def load(path):
    """(brightness picture, pixels of the full-size frame per picture pixel)"""
    path = Path(path)
    kind = path.suffix.lower()
    if kind == '.npy':
        return np.load(path).astype(float), 1
    if kind in ('.orf', '.dng'):
        import rawpy
        with rawpy.imread(str(path)) as raw:
            names = raw.color_desc.decode()
            cell = [names[c] for c in raw.raw_pattern.flatten()]
            if cell[1] != 'G' or cell[2] != 'G':
                raise Unmeasurable(f'{path.name}: colour filter layout {cell} is not RGGB or BGGR')
            return bin_bayer(raw.raw_image_visible)
    from PIL import Image
    a = np.asarray(Image.open(path)).astype(float)
    return (a.mean(axis=2) if a.ndim == 3 else a), 1


def _centred(shape):
    h, w = shape
    yy, xx = np.mgrid[0:h, 0:w].astype(float)
    return xx - (w - 1) / 2, (h - 1) / 2 - yy


# ---- P2: one offset between two frames

def _pull_back(img, x, y, p):
    """img as it would look if the motion p = (dx, dy, roll) had not happened."""
    h, w = img.shape
    c, s = math.cos(p[2]), math.sin(p[2])
    return map_coordinates(img, [(h - 1) / 2 - (s * x + c * y + p[1]), c * x - s * y + p[0] + (w - 1) / 2],
                           order=3, mode='nearest')


def _coarse_shift(ref, img):
    win = np.outer(np.hanning(ref.shape[0]), np.hanning(ref.shape[1]))
    f = np.fft.rfft2((img - img.mean()) * win) * np.conj(np.fft.rfft2((ref - ref.mean()) * win))
    c = np.fft.irfft2(f, ref.shape)
    r, k = np.unravel_index(np.argmax(c), c.shape)
    r, k = (v - n if v > n // 2 else v for v, n in ((r, ref.shape[0]), (k, ref.shape[1])))
    return float(k), float(-r)


def register(ref, img, tiles=(6, 8)):
    """The shift and rotation from ref to img, with an uncertainty from how well separate tiles agree."""
    ref, img = np.asarray(ref, float), np.asarray(img, float)
    if ref.shape != img.shape:
        raise ValueError('the two pictures differ in size')
    ref, img = gaussian_filter(ref, 1.0), gaussian_filter(img, 1.0)
    x, y = _centred(ref.shape)
    p = np.array([*_coarse_shift(ref, img), 0.0])
    edge = int(max(abs(p[0]), abs(p[1]))) + 12
    inner = (slice(edge, -edge), slice(edge, -edge))
    if ref[inner].size < 10000:
        raise Unmeasurable('the shift is too large for the frame')

    def slopes(a):
        gy, gx = np.gradient(a)
        return gx, -gy

    for _ in range(30):
        back = _pull_back(img, x, y, p)
        gx, gy = slopes(back)
        a = np.stack([v[inner].ravel() for v in (gx, gy, gy * x - gx * y, back, np.ones_like(back))], 1)
        sol = np.linalg.lstsq(a.T @ a, a.T @ (ref - back)[inner].ravel(), rcond=None)[0]
        p += sol[:3]
        if abs(sol[:2]).max() < 1e-4 and abs(sol[2]) < 1e-7:
            break
    back = _pull_back(img, x, y, p)
    if np.corrcoef(ref[inner].ravel(), back[inner].ravel())[0, 1] < 0.5:
        raise Unmeasurable('the two pictures do not match (no detail, or a different scene)')

    # what each tile still wants to move by: its scatter is the honest error
    gx, gy = slopes(back)
    left, where = [], []
    rows, cols = (np.linspace(edge, n - edge, k + 1).astype(int) for n, k in zip(ref.shape, tiles))
    for r0, r1 in zip(rows, rows[1:]):
        for c0, c1 in zip(cols, cols[1:]):
            t = (slice(r0, r1), slice(c0, c1))
            a = np.stack([v[t].ravel() for v in (gx, gy, back, np.ones_like(back))], 1)
            left.append(np.linalg.lstsq(a.T @ a, a.T @ (ref - back)[t].ravel(), rcond=None)[0][:2])
            where.append((x[t].mean(), y[t].mean()))
    left, where = np.array(left), np.array(where)
    each = 1.4826 * np.median(np.abs(left - np.median(left, 0)))
    n = len(left)
    return Offset(p[0], p[1], p[2], each / math.sqrt(n), each / math.sqrt((where ** 2).sum()))


# ---- P3: a clock grid

def irregular_times(seconds, n, seed=0):
    """n times over the exposure with uneven gaps, so that steps in the motion cannot hide between the samples."""
    r = np.random.default_rng(seed)
    return [float(round(v, 3)) for v in (np.arange(n) + r.uniform(0.05, 0.95, n)) * seconds / n]


def _spots(img):
    img = np.asarray(img, float)
    low = np.median(img)
    noise = 1.4826 * np.median(np.abs(img - low)) + 1e-9
    soft = gaussian_filter(img - low, 1.5)
    found, n = label(soft > max(8 * noise / 5, 0.15 * soft.max()))
    x, y = _centred(img.shape)
    out = []
    for i in range(1, n + 1):
        rr, cc = np.nonzero(found == i)
        r, c = (int(round(np.average(v, weights=soft[rr, cc]))) for v in (rr, cc))
        t = (slice(max(r - 7, 0), r + 8), slice(max(c - 7, 0), c + 8))
        v = img[t] - low
        if v.sum() < 20 * noise * math.sqrt(v.size):
            continue                                                   # noise, not a dot
        px, py = (v * x[t]).sum() / v.sum(), (v * y[t]).sum() / v.sum()
        spread = math.sqrt((((x[t] - px) ** 2 + (y[t] - py) ** 2) / 2).sum())
        out.append((px, py, noise * spread / v.sum()))
    return np.array(out).reshape(-1, 3)


def find_spots(img):
    """Centres of the bright dots, in pixels from the frame centre."""
    return _spots(img)[:, :2]


def grid_order(spots, rows, cols):
    """The dots in reading order. The target has to be roughly upright in the frame."""
    if len(spots) != rows * cols:
        raise Unmeasurable(f'{len(spots)} dots found, {rows * cols} expected')
    s = np.asarray(spots)
    s = s[np.argsort(-s[:, 1])].reshape(rows, cols, -1)
    for upper, lower in zip(s, s[1:]):
        if upper[:, 1].min() <= lower[:, 1].max():
            raise Unmeasurable('the rows of dots overlap: turn the target upright')
    return np.concatenate([row[np.argsort(row[:, 0])] for row in s])


def track(all_lit, run, rows, cols, times):
    """Where the picture was at each time, from a frame with every dot at rest and the exposure under test."""
    if len(times) != rows * cols:
        raise ValueError('one time per dot is needed')
    rest = grid_order(_spots(all_lit), rows, cols)
    seen = _spots(run)
    if len(seen) != len(rest):
        raise Unmeasurable(f'{len(seen)} dots found in the run, {len(rest)} expected')
    apart = np.hypot(*(rest[:, None, :2] - rest[None, :, :2]).transpose(2, 0, 1))
    reach = 0.45 * apart[apart > 0].min()
    gap = np.hypot(*(rest[:, None, :2] - seen[None, :, :2]).transpose(2, 0, 1))
    near = gap.argmin(1)
    if len(set(near)) != len(rest) or gap[np.arange(len(rest)), near].max() > reach:
        raise Unmeasurable('a dot moved too far to be told from its neighbour: space the dots wider')
    at = seen[near]
    out = []
    for t in sorted(set(times)):
        i = [k for k, v in enumerate(times) if v == t]
        a, b = rest[i, :2], at[i, :2]
        sigma = float(np.sqrt((rest[i, 2] ** 2 + at[i, 2] ** 2).mean() / len(i)))
        if len(i) == 1:
            out.append(Sample(t, *(b - a)[0].tolist(), None, sigma))
            continue
        ca, cb = a.mean(0), b.mean(0)
        h = (a - ca).T @ (b - cb)
        roll = math.atan2(h[0, 1] - h[1, 0], h[0, 0] + h[1, 1])
        c, s = math.cos(roll), math.sin(roll)
        out.append(Sample(t, *(cb - np.array([[c, -s], [s, c]]) @ ca).tolist(), roll, sigma))
    return out


def judge(samples, want, seconds, tolerance_px, max_gap_s, within=0.10):
    """P3's rule: right direction, net displacement within 10 %, every sample within the tolerance of smooth motion.

    want(t) is the commanded picture motion (x, y) in pixels. Set tolerance_px and max_gap_s before the run.
    """
    ts = [s.t for s in samples]
    sigma = max((s.sigma for s in samples), default=math.nan)
    gaps = np.diff([0, *ts, seconds])
    if len(samples) < 4 or gaps.max() > max_gap_s:
        return Verdict('inconclusive', f'samples are up to {gaps.max():.1f} s apart, {max_gap_s} s allowed', sigma_px=sigma)
    if 3 * sigma > tolerance_px:
        return Verdict('inconclusive', f'the measuring error ({sigma:.3f} px) is too large for the tolerance', sigma_px=sigma)
    got = np.array([(s.x, s.y) for s in samples])
    cmd = np.array([want(t) for t in ts], float)
    # got = scale x cmd + a fixed offset; what is left is the departure from smooth motion
    c, g = cmd - cmd.mean(0), got - got.mean(0)
    scale = float((c * g).sum() / (c * c).sum())
    worst = float(np.hypot(*(g - scale * c).T).max())
    net_cmd, net_got = cmd[-1] - cmd[0], got[-1] - got[0]
    length = float(np.hypot(*net_cmd))
    along = float(net_got @ net_cmd) / length
    across = float(net_cmd[0] * net_got[1] - net_cmd[1] * net_got[0]) / length
    done = dict(scale=scale, worst_px=worst, sigma_px=sigma)
    if along <= 0 or abs(across) > within * length:
        return Verdict('fail', f'wrong direction: {along:.2f} px along, {across:.2f} px across, {length:.2f} px asked', **done)
    if abs(along - length) > within * length:
        return Verdict('fail', f'net displacement {along:.2f} px, {length:.2f} px asked', **done)
    if worst > tolerance_px:
        return Verdict('fail', f'not smooth: {worst:.2f} px off, {tolerance_px} px allowed', **done)
    return Verdict('pass', 'direction, displacement and smoothness within the limits', **done)


# ---- command line

def _pair(a, b):
    (ia, sa), (ib, sb) = load(a), load(b)
    if sa != sb:
        raise Unmeasurable('the two files are of different kinds')
    return ia, ib, sa


def main():
    ap = argparse.ArgumentParser(description='Measure sensor motion from probe photos.')
    sub = ap.add_subparsers(dest='what', required=True)
    p = sub.add_parser('offset')
    p.add_argument('centre')
    p.add_argument('offset')
    p = sub.add_parser('times')
    p.add_argument('--seed', type=int, default=0)
    q = sub.add_parser('track')
    q.add_argument('all_lit')
    q.add_argument('run')
    q.add_argument('--times', required=True)
    for name in ('--rate-x', '--rate-y', '--tolerance', '--max-gap'):
        q.add_argument(name, type=float, required=True)
    for s in (p, q):
        s.add_argument('--rows', type=int, required=True)
        s.add_argument('--cols', type=int, required=True)
        s.add_argument('--seconds', type=float, required=True)
    a = ap.parse_args()
    if a.what == 'times':
        print(json.dumps(irregular_times(a.seconds, a.rows * a.cols, a.seed)))
        return 0
    try:
        if a.what == 'offset':
            ref, img, k = _pair(a.centre, a.offset)
            m = register(ref, img)
            print(f'x {m.x * k:+.3f} px   y {m.y * k:+.3f} px   (+- {m.sigma_xy * k:.3f})   '
                  f'rotation {math.degrees(m.roll):+.4f} degrees (+- {math.degrees(m.sigma_roll):.4f})')
            return 0
        ref, img, k = _pair(a.all_lit, a.run)
        samples = track(ref, img, a.rows, a.cols, json.loads(Path(a.times).read_text()))
        for s in samples:
            roll = '' if s.roll is None else f'   {math.degrees(s.roll):+.4f} degrees'
            print(f'{s.t:7.3f} s   x {s.x * k:+8.3f}   y {s.y * k:+8.3f} px{roll}')
        v = judge(samples, lambda t: (a.rate_x * t / k, a.rate_y * t / k), a.seconds, a.tolerance / k, a.max_gap)
        print(f'{v.verdict.upper()}: {v.reason}' + (f' (figures in {k} x {k} pixel cells)' if k > 1 else ''))
        return 0 if v.verdict == 'pass' else 1
    except Unmeasurable as e:
        print('INCONCLUSIVE:', e)
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
