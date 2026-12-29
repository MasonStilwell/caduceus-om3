#!/usr/bin/env python3
"""Put one tracker probe into a firmware package: BASE -> OUT/E1479999.BIN.

  . ~/om3-work/env.sh
  python3 astro/build_astro.py --base "$OM3_STOCK" --src astro/src/probe0.s --id astro-p0-1 --out ~/om3-work/astro-p0

BASE is the official 1.1 file (probe builds) or a released Caduceus firmware build (combined builds, from tracker v1).
The probe's code goes to LO..HI, a part of section 4's gap that no released build uses, at the same address in both.
Nothing is written to a card. The output is OM firmware: it never goes in the repo.

A probe source defines the handler of each hook site it wants (HOOKS below); the other sites stay as they are. When
the event happens, the probe's handler runs first. Then whatever BASE had there runs: the camera's own call, or
Caduceus's handler, which goes on to the camera's.

The start-up copies section 1, 2, 3 and 4 one after another while section 1's code already runs (the stabiliser's first
command goes out then). So a site before section 4 does not jump to our code: it jumps to a gate in section 1, which
runs the camera's own call alone until section 4 is marked ready.
"""
import argparse
import hashlib
import json
import os
import struct
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / 'firmware'))
from oe_container import encode, parse, wordsum  # noqa: E402

MAIN = 0x60021020                    # where the main block starts in memory
LO, HI = 0x60ab8000, 0x60ac8000      # the tracker's reservation
GAP_END = 0x60ad8000                 # section 4's gap, camera-proven to here (upstream's GX5 probe, 2026-11-27)
END_WORD = 0x60045e94                # the start-up loader's end of section 4
SECTION_4_END = 0x60a8f800           # ... its stock value
PAGE = 0x800
SECTION_4 = 0x60820000               # where it starts
READY = 0xa32de58c                   # the start-up sets bit N-1 when section N is copied and set up
GATE_LO, GATE_HI = 0x6031ef44, 0x6031effc    # the gates: section 1's loaded tail, free in every base (4 bytes left, as
                                     # upstream's .ext3)
SECTION_1_WORD, SECTION_1_END = 0x60045e84, 0x6031f000    # the start-up loader's end of section 1
assert SECTION_4_END < LO < HI <= GAP_END

BASES = {                            # sha256 of the whole package -> name
    '8c133084414533159f587bf46bfb4152714c4074312a47c8d8503e33d605696d': 'stock 1.1',
    'b025208121577f4a5144882c9cde12dcafb7457fa5885b3518dee059f1309c0e': 'Caduceus v0.42.1',
}


class Refuse(Exception):
    """The build would not be safe or would not be what it claims."""


@dataclass(frozen=True)
class Site:
    addr: int
    stock: bytes                     # the camera's own call there: cd disp16 regs frame, or dd disp32 regs frame
    handler: str                     # the probe's routine, `call HANDLER,[d2,d3,a2,a3],36`, a1 = the site's sp
    jumps: tuple = ()                # handlers known Caduceus releases jump to from here
    never_early: str = ''            # why the site needs no gate: who calls it, and what that waits for


def _site(addr, stock, *rest):
    return Site(addr, bytes.fromhex(stock), *rest)


# All found by reading the code; astro/NOTES.md says what is known about each. The handler sees the site's registers
# (a1 is its sp instead). Only half, over and lover run in a task: elsewhere count on an interrupt, and do not wait.
HOOKS = {
    # each half-press and release: a0 = the event word. Task HLS_EVENT, which the shutter waits for
    'half': _site(0x60415216, 'cd2d01f024', 'at_half', (0x6031e93c,),
                  'only section 6 calls it (0x60af1445), and that starts after the wait for sections 6 and 7 (upstream, 2026-11-17)'),
    # a command goes to the shutter driver (and others: filter on d1): d1 = command, a2 = its record, +2 the type
    'shut': _site(0x60134176, 'cd70240004', 'at_shut'),
    # the shutter driver reports: d0 = event bits, d1 = the request, +0 command, +2 type (0 light, 1 dark)
    'curt': _site(0x60180516, 'cd67f8f024', 'at_curt'),
    # each step of a capture: d1 = step, (20,a1) = its object, whose first word is the capture
    'step': _site(0x6089b152, 'dd1c368efff018', 'at_step'),
    # a command goes to the stabiliser: a0 = the transaction, +28 its packet. And its answer: d2 = error, a3 = packet
    'send': _site(0x6016da32, 'cdd9270004', 'at_send'),
    'reply': _site(0x6016da6c, 'cd7b1b2014', 'at_reply'),
    # TAKE_MAIN says the exposure is over: stills and Bulb; Live Time
    'over': _site(0x603ddf1e, 'dd91adf3ffe01c', 'at_over'),
    'lover': _site(0x603df07b, 'dd349cf3ffe01c', 'at_lover'),
    # two raw frames are combined: Multiple Exposure and Image Overlay, a0 = the parameters; Live GND's last step, same
    'pair': _site(0x6055ba87, 'dd1b65f5fff010', 'at_pair'),
    'gnd': _site(0x608a1826, 'cd1912f04c', 'at_gnd'),
}


def _hash(b):
    return hashlib.sha256(b).hexdigest()


def read_base(raw):
    """(name, components) of a package we know byte for byte."""
    name = BASES.get(_hash(raw))
    if name is None:
        raise Refuse(f'not a known base: sha256 {_hash(raw)}')
    comps = parse(raw)
    if not all(c['checksum_ok'] for c in comps) or comps[0]['addr'] != 0x50000000:
        raise Refuse('the base package does not check out')
    return name, comps


def read_site(m, site):
    """What runs at the site now: ('call', target, register mask, frame) or ('jmp', target)."""
    at = site.addr - MAIN
    now = bytes(m[at:at + len(site.stock)])
    if now == site.stock:
        disp, regs, frame = struct.unpack({0xcd: '<hBB', 0xdd: '<iBB'}[now[0]], now[1:])
        return 'call', site.addr + disp, regs, frame
    if now[0] == 0xdc:
        target = (site.addr + struct.unpack('<i', now[1:5])[0]) & 0xffffffff
        if target in site.jumps:
            return 'jmp', target
    raise Refuse(f'hook site {site.addr:#x} holds {now.hex()}: neither the stock call nor a known Caduceus handler')


def place(m, blob):
    """Put the code in our range and have the loader copy just that far. Returns the new end of section 4."""
    if len(blob) > HI - LO:
        raise Refuse(f'the code is too large: {len(blob)} bytes, {HI - LO} reserved')
    word = END_WORD - MAIN
    if bytes(m[word - 2:word]) != b'\xfc\xcc':
        raise Refuse('the start-up loader is not the one we know')
    old, = struct.unpack_from('<I', m, word)
    if not SECTION_4_END <= old <= LO:
        raise Refuse(f'the base loads section 4 to {old:#x}, past our start {LO:#x}')
    if set(m[old - MAIN:HI - MAIN]) != {0xff}:
        raise Refuse(f'our range is in use in the base ({old:#x}..{HI:#x} is not empty)')
    end = LO + max(PAGE, (len(blob) + PAGE - 1) // PAGE * PAGE)
    m[LO - MAIN:LO - MAIN + len(blob)] = blob
    struct.pack_into('<I', m, word, end)
    return end


def _regs(mask):
    names = [n for bit, n in ((0x80, 'd2'), (0x40, 'd3'), (0x20, 'a2'), (0x10, 'a3')) if mask & bit]
    if mask & 0x0f:
        raise Refuse(f'register mask {mask:#x} is not one we handle')
    return '[' + ','.join(names) + ']'


def _glue(name, site, was):
    """Enters from the site by jmp, inside the stock caller's frame. All registers and the stack reach what ran there
    before unchanged. The handler gets the site's sp in a1."""
    lines = [f'at_in_{name}:', ' add -20,sp', ' mov d0,(4,sp)', ' mov d1,(8,sp)', ' mov a0,(12,sp)', ' mov a1,(16,sp)',
             ' mov sp,a1', ' add 20,a1',
             f' call {site.handler},[d2,d3,a2,a3],36',
             ' mov (4,sp),d0', ' mov (8,sp),d1', ' mov (12,sp),a0', ' mov (16,sp),a1', ' add 20,sp']
    if was[0] == 'call':
        lines += [f' call at_was_{name},{_regs(was[2])},{was[3]}', f' jmp at_back_{name}']
    else:
        lines += [f' jmp at_was_{name}']
    return '\n'.join(lines) + '\n'


def _jmp(at, to):
    return b'\xdc' + struct.pack('<i', to - at)


def _call(at, to, regs, frame):
    d = to - at
    return (b'\xcd' + struct.pack('<h', d) if -0x8000 <= d < 0x8000 else b'\xdd' + struct.pack('<i', d)) + bytes([regs, frame])


def gates(sites):
    """{name: (site, what runs there now, our entry)} -> (the code at GATE_LO, {name: its gate}). A gate changes no register
    and stays inside the stock caller's frame."""
    code = b'\xfe\x02' + struct.pack('<IB', READY, 1 << 3) + b'\xdf\x00\x04'       # btst 8,(READY); ret [],4
    where = {}
    for name, (site, was, entry) in sites.items():
        if was[0] != 'call':
            raise Refuse(f'{name}: only the camera\'s own call can be gated')
        at = where[name] = GATE_LO + len(code)
        code += _call(at, GATE_LO, 0, 4) + b'\xc8\x07' + _jmp(at + 7, entry)       # not ready: beq over the jmp
        code += _call(at + 12, *was[1:])
        code += _jmp(GATE_LO + len(code), site.addr + len(site.stock))
    return (code if where else b''), where


def place_gates(m, code):
    if len(code) > GATE_HI - GATE_LO:
        raise Refuse(f'the gates are too large: {len(code)} bytes, {GATE_HI - GATE_LO} free')
    if struct.unpack_from('<I', m, SECTION_1_WORD - MAIN)[0] != SECTION_1_END:
        raise Refuse('the start-up loader does not copy section 1 as we know it')
    if set(m[GATE_LO - MAIN:GATE_HI - MAIN]) != {0xff}:
        raise Refuse(f'the gates\' place {GATE_LO:#x} is in use in the base')
    m[GATE_LO - MAIN:GATE_LO - MAIN + len(code)] = code


def _run(*cmd):
    r = subprocess.run([str(c) for c in cmd], capture_output=True, text=True)
    if r.returncode:
        raise Refuse((r.stderr or r.stdout).strip())
    return r.stdout


def _symbols(tools, elf):
    rows = (line.split() for line in _run(tools / 'binutils/nm-new', elf).splitlines())
    return {r[2]: int(r[0], 16) for r in rows if len(r) == 3}


def build(base, src, build_id, out, tools):
    base, src, out, tools = Path(base), Path(src), Path(out), Path(tools)
    if not (build_id.isascii() and build_id.isprintable() and 0 < len(build_id) <= 40 and '"' not in build_id):
        raise Refuse('the build id must be 1 to 40 plain characters')
    raw = base.read_bytes()
    base_name, comps = read_base(raw)
    main = comps[0]
    m = bytearray(main['dec'])
    out.mkdir(parents=True, exist_ok=True)

    asm = [tools / 'gas/as-new', '-I', out, '-I', HERE / 'src']
    _run(*asm, '-o', out / 'probe.o', src)
    defined = _symbols(tools, out / 'probe.o')
    used = {n: s for n, s in HOOKS.items() if s.handler in defined}
    if not used:
        raise Refuse(f'{src.name} defines no hook handler ({", ".join(s.handler for s in HOOKS.values())})')
    was = {n: read_site(m, s) for n, s in used.items()}
    (out / 'glue.s').write_text(
        ' .section .astro.enter,"ax"\n' + ''.join(_glue(n, used[n], was[n]) for n in used) +
        f' .globl at_id\nat_id: .asciz "{build_id}"\n .globl at_base\nat_base: .asciz "{base_name}"\n .balign 4\n' +
        ''.join(f' .globl at_in_{n}\n' for n in used))
    _run(*asm, '-o', out / 'glue.o', out / 'glue.s')
    names = [f'--defsym=at_was_{n}={w[1]:#x}' for n, w in was.items()]
    names += [f'--defsym=at_back_{n}={used[n].addr + len(used[n].stock):#x}' for n in used]
    _run(tools / 'ld/ld-new', '-T', HERE / 'src/astro.ld', *names, '-o', out / 'probe.elf', out / 'glue.o', out / 'probe.o')
    _run(tools / 'binutils/objcopy', '-O', 'binary', '-j', '.astro', out / 'probe.elf', out / 'probe.bin')
    blob, sym = (out / 'probe.bin').read_bytes(), _symbols(tools, out / 'probe.elf')
    if sym['at_start'] != LO or sym['at_end'] - LO != len(blob):
        raise Refuse('the linked code is not where it should be')

    end = place(m, blob)
    entry = {n: sym[f'at_in_{n}'] for n in used}
    gate_code, gate = gates({n: (s, was[n], entry[n]) for n, s in used.items() if s.addr < SECTION_4 and not s.never_early})
    if gate:
        place_gates(m, gate_code)
    for n, s in used.items():
        size = len(s.stock)
        m[s.addr - MAIN:s.addr - MAIN + size] = _jmp(s.addr, gate.get(n, entry[n])) + b'\xcb' * (size - 5)

    # nothing else may differ from the base
    mine = [(LO, LO + len(blob)), (END_WORD, END_WORD + 4), (GATE_LO, GATE_LO + len(gate_code))] + [(s.addr, s.addr + len(s.stock)) for s in used.values()]
    back = bytearray(m)
    for lo, hi in mine:
        back[lo - MAIN:hi - MAIN] = main['dec'][lo - MAIN:hi - MAIN]
    if bytes(back) != main['dec']:
        raise Refuse('a byte outside the probe changed')

    trl = bytearray(main['trl'])
    struct.pack_into('<I', trl, 28, 0)
    struct.pack_into('<I', trl, 28, -(wordsum(main['hdr']) + wordsum(bytes(m)) + wordsum(bytes(trl))) & 0xffffffff)
    pkg = b''.join([main['hdr'], encode(bytes(m)), bytes(trl)] + [c['hdr'] + c['enc'] + c['trl'] for c in comps[1:]])
    again = parse(pkg)
    if len(pkg) != len(raw) or not all(c['checksum_ok'] for c in again) or again[0]['dec'] != bytes(m):
        raise Refuse('the finished package does not read back')

    (out / 'main.bin').write_bytes(bytes(m))
    (out / 'E1479999.BIN').write_bytes(pkg)
    report = dict(id=build_id, base=base_name, base_sha256=_hash(raw), source=src.name, source_sha256=_hash(src.read_bytes()),
                  code_bytes=len(blob), loaded_to=end, extra_load_bytes=end - struct.unpack_from('<I', main['dec'], END_WORD - MAIN)[0],
                  hooks={n: dict(site=hex(used[n].addr), chained_to=hex(was[n][1]), **({'gate': hex(gate[n])} if n in gate else {}))
                         for n in used}, gate_bytes=len(gate_code),
                  package_sha256=_hash(pkg), main_sha256=_hash(bytes(m)),
                  symbols={k: hex(v) for k, v in sorted(sym.items()) if k.startswith(('at_', 'al_', 'p1_'))})
    (out / 'build.json').write_text(json.dumps(report, indent=1) + '\n')
    return report


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--base', required=True, type=Path)
    ap.add_argument('--src', required=True, type=Path)
    ap.add_argument('--id', required=True)
    ap.add_argument('--out', required=True, type=Path)
    ap.add_argument('--toolchain', type=Path, default=os.environ.get('OM3_TOOLCHAIN', Path.home() / 'om3-work/toolchain/build'))
    a = ap.parse_args()
    try:
        r = build(a.base, a.src, a.id, a.out, a.toolchain)
    except Refuse as e:
        print('Refused:', e)
        return 1
    print(f"{r['id']} on {r['base']}: {r['code_bytes']} bytes at {LO:#x}, section 4 loaded to {r['loaded_to']:#x} "
          f"({r['extra_load_bytes'] // 1024} KiB more than the base)")
    for n, h in r['hooks'].items():
        print(f"  hook {n} at {h['site']}{', gated' if 'gate' in h else ''}, then {h['chained_to']}")
    print(f"  {a.out / 'E1479999.BIN'}  sha256 {r['package_sha256']}")
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
