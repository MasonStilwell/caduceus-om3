"""readlog.py: a probe log is evidence only when it is whole. No camera or workspace needed."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
import readlog  # noqa: E402

HEAD, CPU = 512, 12288


def row(n, us, kind, a=0, b=0):
    return f'{n:3d} {us:10d} {kind:<8} {a:08x} {b:08x}\r\n'


def log(cpus, build='astro-p1-1', writes=2, stamp=0x7a12ff03, stamps=(None,) * 5, lost=(0, 0, 0, 0), presses=1):
    out = (f'OM-3 astro probe log, format 2\r\nbuild={build}\r\nbase=stock 1.1\r\npresses={presses:5d} writes={writes:4d} stamp={stamp:08x}\r\n'
           'n, microseconds since power-on, event, two values in hex\r\n').ljust(HEAD)
    for c in range(4):
        rows = cpus.get(c, [])
        t = f'cpu {c} events={len(rows):4d} lost={lost[c]:5d} stamp={stamps[c] or stamp:08x}\r\n' + ''.join(row(i + 1, *r) for i, r in enumerate(rows))
        if c == 3:
            t += f'END stamp={stamps[4] or stamp:08x}\r\n'
        out += t.ljust(CPU)
    return out.encode()


GOOD = {0: [(1000, 'half', 0x02000100, 1), (9000, 'release', 0x02010100, 1)], 1: [(4000, 'is send', 9, 0)]}


class ReadLog(unittest.TestCase):
    def test_events_of_all_processors_in_time_order(self):
        r = readlog.parse(log(GOOD))
        self.assertEqual((r['build'], r['base'], r['presses'], r['writes']), ('astro-p1-1', 'stock 1.1', 1, 2))
        self.assertEqual([(e['us'], e['cpu'], e['kind']) for e in r['events']],
                         [(1000, 0, 'half'), (4000, 1, 'is send'), (9000, 0, 'release')])
        self.assertEqual((r['events'][0]['a'], r['events'][0]['b']), (0x02000100, 1))
        self.assertEqual(r['problems'], [])

    def problem(self, raw, words):
        self.assertTrue(any(words in p for p in readlog.parse(raw)['problems']), readlog.parse(raw)['problems'])

    def test_lost_events(self):
        self.problem(log(GOOD, lost=(0, 3, 0, 0)), '3 events lost')

    def test_a_file_that_stops_early(self):
        self.problem(log(GOOD)[:20000], 'cut short')

    def test_parts_of_an_older_file(self):
        """The counts start again at each power-on: only the stamp tells an old part from a new one."""
        for part in range(5):
            stamps = [None] * 5
            stamps[part] = 0x7a12ff04
            with self.subTest(part=part):
                self.problem(log(GOOD, stamps=stamps), 'two different writes')

    def test_a_log_of_the_first_format(self):
        with self.assertRaises(ValueError):
            readlog.parse(log(GOOD).replace(b'format 2', b'format 1'))

    def test_a_missing_row(self):
        raw = log(GOOD).replace(row(2, 9000, 'release', 0x02010100, 1).encode(), b' ' * 45)
        self.problem(raw, 'cpu 0: 1 of 2 events')

    def test_time_that_runs_backwards(self):
        self.problem(log({0: [(9000, 'half'), (100, 'release')]}), '35 minutes')

    def test_the_wrong_build(self):
        self.assertEqual(readlog.parse(log(GOOD), build='astro-p1-1')['problems'], [])
        self.assertTrue(readlog.parse(log(GOOD), build='astro-p1-2')['problems'])

    def test_something_else(self):
        with self.assertRaises(ValueError):
            readlog.parse(b'\xff' * 100)


if __name__ == '__main__':
    unittest.main()
