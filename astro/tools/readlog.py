#!/usr/bin/env python3
"""Read a probe's OM3MOD/ASTRO.TXT: the events of the camera's processors in one time order, and what is wrong with the
file. A log with a problem is not evidence: repeat the run.

usage: readlog.py ASTRO.TXT [--build ID]
"""
import argparse
import re
import sys
from pathlib import Path

HEAD, CPU, CPUS = 512, 12288, 4          # astro/src/alog.s
ROW = re.compile(r'^ *(\d+) +(\d+) (.{8}) ([0-9a-f]{8}) ([0-9a-f]{8})$')


def parse(raw, build=None):
    text = raw.decode('latin1')
    if not text.startswith('OM-3 astro probe log, format 2\r\n'):
        raise ValueError('not a probe log')
    head = text[:HEAD]

    def field(name, where, kind=r'\d+'):
        m = re.search(rf'{name}= *({kind})', where)
        return m and (int(m[1]) if kind == r'\d+' else m[1].strip())

    r = dict(build=field('build', head, r'[^\r]*'), base=field('base', head, r'[^\r]*'),
             presses=field('presses', head), writes=field('writes', head), stamp=field('stamp', head, r'[0-9a-f]{8}'), events=[], problems=[])
    bad = r['problems'].append
    if build is not None and r['build'] != build:
        bad(f"the log is from build {r['build']}, not {build}")
    if len(raw) != HEAD + CPUS * CPU:
        bad(f'the file is cut short or not whole: {len(raw)} bytes, not {HEAD + CPUS * CPU}')
    lost, stamps = 0, {r['stamp']}
    for c in range(CPUS):
        part = text[HEAD + c * CPU:HEAD + (c + 1) * CPU]
        if not part.startswith(f'cpu {c} '):
            bad(f'cpu {c}: no list')
            continue
        lines = part.split('\r\n')
        rows = [m for m in map(ROW.match, lines[1:]) if m]
        n = field('events', lines[0])
        stamps.add(field('stamp', lines[0], r'[0-9a-f]{8}'))
        lost += field('lost', lines[0]) or 0
        if len(rows) != n or [int(m[1]) for m in rows] != list(range(1, len(rows) + 1)):
            bad(f'cpu {c}: {len(rows)} of {n} events are there')
        times = [int(m[2]) for m in rows]
        if times != sorted(times):
            bad(f'cpu {c}: the clock started again (it does every 35 minutes): keep a run shorter')
        r['events'] += [dict(us=int(m[2]), cpu=c, n=int(m[1]), kind=m[3].strip(), a=int(m[4], 16), b=int(m[5], 16)) for m in rows]
    if lost:
        bad(f'{lost} events lost: the list was full')
    end = re.search(r'END stamp=([0-9a-f]{8})', text[HEAD + (CPUS - 1) * CPU:])
    if not end:
        bad('the file is cut short: no end line')
    elif stamps != {end[1]}:
        bad('its parts are from two different writes')
    r['events'].sort(key=lambda e: (e['us'], e['cpu'], e['n']))
    return r


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('log', type=Path)
    ap.add_argument('--build', help='the build id the log must be from')
    a = ap.parse_args()
    try:
        r = parse(a.log.read_bytes(), a.build)
    except (OSError, ValueError) as e:
        print(f'{a.log}: {e}', file=sys.stderr)
        return 2
    print(f"{r['build']} on {r['base']}: {r['presses']} half-presses, {len(r['events'])} events, write {r['writes']}")
    was = None
    for e in r['events']:
        step = '' if was is None else f"+{(e['us'] - was) / 1000:.3f}"
        print(f"{e['us'] / 1e6:12.6f} s {step:>12} ms  cpu {e['cpu']}  {e['kind']:<8} {e['a']:08x} {e['b']:08x}")
        was = e['us']
    for p in r['problems']:
        print('NOT EVIDENCE:', p)
    return 1 if r['problems'] else 0


if __name__ == '__main__':
    raise SystemExit(main())
