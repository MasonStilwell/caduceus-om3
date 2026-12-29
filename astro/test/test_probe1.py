"""P1 in the emulator. om-emu takes no real still and has no stabiliser, so most of P1's places are never reached there:
these tests enter each one with made-up registers. They show that our code reads and logs what it is given and hands the
camera's code everything unchanged. They do not show that the events mean what we think: that needs the OM-3.

Run: . ~/om3-work/env.sh; python3 astro/test/test_probe1.py
"""
import re
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import emu  # noqa: E402

if emu.READY:
    import build_astro as ba
    import oe_container as oc
    import readlog

ID = 'astro-p1-1'
CFG = f'{ID}\r\nlog=on\r\n'.encode()
SCRATCH, SP = 0x1000, 0x800                  # the made-up stack and records of one entry


def words(*w):
    return struct.pack(f'<{len(w)}I', *(x & 0xffffffff for x in w)).hex()


def at(off):
    return f'scratch+{off}'


# name -> the registers and memory at the site: what the camera's code would have there
REC, OBJ, ITEM = 0x100, 0x200, 0x300


def shut(cmd, kind=0):
    return dict(regs=dict(d0=33037, d1=cmd, a2=at(REC)), mem=[[at(REC), words(cmd | kind << 16, 1234)]])


def curt(bits, cmd=144, kind=0):
    return dict(regs=dict(d0=bits, d1=at(REC), a0=0x629d1000, a1=0x601800de, a2=at(REC)),
                mem=[[at(REC), words(cmd | kind << 16, 0, 0, 0, 987654)]])


def step(n, flags):
    return dict(regs=dict(d0=198, d1=n), mem=[[at(SP + 20), f'={at(OBJ)}'], [at(OBJ), f'={at(ITEM)}'], [at(ITEM + 140), words(flags)]])


def packet(i, *args):
    return [[at(REC + 28), f'={at(OBJ)}'], [at(OBJ + 12), words(i, *args)]]


def send(i, *args):
    return dict(regs=dict(a0=at(REC), a3=at(REC)), mem=packet(i, *args))


def reply(i, err, *args):
    return dict(regs=dict(a0=at(REC), d2=err, a3=at(OBJ)), mem=packet(i, *args))


HALF = dict(regs=dict(d0=0x100, d1=0x55, a0=at(REC), a1=0x66), mem=[[at(REC), words(0x02000100)]])
OVER = dict(regs=dict(d0=1, d1=2, a0=3, a1=4), mem=[])
PAIR = dict(regs=dict(a0=at(REC), a1=at(0x700), a2=at(OBJ)),
            mem=[[at(REC + 16), words(5208 << 16, 3912 << 16)], [at(OBJ + 12), words(0x1111, 0x2222, 0x3333)]])
GND = dict(regs=dict(a0=at(REC)), mem=[[at(REC), words(1, 0, 0xa8000000, 0xaa000000, 0xac000000, 0x00100207, 0x3ff0)]])


@unittest.skipUnless(emu.READY, 'no firmware workspace')
class Probe1(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.dir.cleanup)
        cls.r = ba.build(emu.STOCK, emu.ROOT / 'astro/src/probe1.s', ID, Path(cls.dir.name) / 'build', emu.TOOLS)
        cls.sym = {k: int(v, 16) for k, v in cls.r['symbols'].items()}
        cls.image = Path(cls.dir.name) / 'build/main.bin'
        cls.stock = Path(cls.dir.name) / 'stock.bin'
        cls.stock.write_bytes(oc.parse(emu.STOCK.read_bytes())[0]['dec'])

    def setUp(self):
        t = tempfile.TemporaryDirectory(dir=self.dir.name)
        self.addCleanup(t.cleanup)
        self.tmp = t.name

    def enter(self, name, how):
        """One entry at a hook site, up to the first instruction of the camera's routine that is called there."""
        site = ba.HOOKS[name]
        target = ba.read_site(oc.parse(emu.STOCK.read_bytes())[0]['dec'], site)[1]
        frame = 40                                                   # room below the site's sp; its own frame is not run
        return {'call': dict(fn=site.addr, entry=site.addr, frame=[0, frame], stops=[target], sp=at(SP + frame), scratch=SCRATCH,
                             regs=how['regs'], mem=how['mem'], read=[[at(0), SCRATCH]])}

    def events(self, *entries, press=True, cfg=CFG, wait=2500, check=True):
        steps = ([{'key': 's1'}] if press else []) + [self.enter(*e) for e in entries] + [{'wait': wait}]
        out, _, card = emu.sites(self.image, emu.card_with(self.tmp, 'ASTRO.CFG', cfg), self.tmp, steps, self.sym['at_writer'])
        raw = emu.read_file(card, self.tmp, 'ASTRO.TXT')
        if raw is None:
            return None
        r = readlog.parse(raw, ID)
        if check:
            self.assertEqual(r['problems'], [])
        return [(e['kind'], e['a'], e['b']) for e in r['events'] if e['kind'] not in ('half', 'release', 'full', 'full up', 'tilt')]

    # --- it may not change anything for the camera

    def same_as_stock(self, cases, before):
        steps = before + [self.enter(*c) for c in cases]
        card = emu.card_with(self.tmp, 'ASTRO.CFG', CFG)
        ours, _, _ = emu.sites(self.image, card, self.tmp, steps, self.sym['at_writer'])
        theirs, _, _ = emu.sites(self.stock, card, self.tmp, steps)
        for (name, _), a, b in zip(cases, ours, theirs):
            with self.subTest(site=name):
                self.assertEqual((a['end'], b['end']), ('stop', 'stop'))

                def seen(x):
                    low = int(x['scratch'], 16) if isinstance(x['scratch'], str) else x['scratch']
                    regs = [x['regs'][k] for k in ('d0', 'd1', 'd2', 'd3', 'a0', 'a1', 'a2', 'a3')]
                    regs = [int(v, 16) if isinstance(v, str) else v for v in regs]
                    mem = bytes.fromhex(x['reads'][0]['hex'])
                    # not compared: the dead stack below the site's sp, and (0,sp), where the call puts its return address
                    return [v - low if low <= v < low + SCRATCH else v for v in regs], mem[:0x700], mem[SP + 4:]
                self.assertEqual(seen(a), seen(b))

    EVERY = [('half', HALF), ('shut', shut(24)), ('curt', curt(0x60000)), ('step', step(0x10000040, 1)), ('send', send(12, 0x00050000)),
             ('reply', reply(20, 0, 7, 8, 9)), ('over', OVER), ('lover', OVER), ('pair', PAIR), ('gnd', GND)]

    def test_the_camera_sees_the_same_registers_and_stack_at_every_site(self):
        self.assertEqual({n for n, _ in self.EVERY}, set(self.r['hooks']))
        self.same_as_stock(self.EVERY, [{'key': 's1'}])

    def test_while_our_code_is_not_loaded_yet_the_camera_runs_its_own(self):
        """The stabiliser's first command goes out while the start-up still copies the later sections (NOTES.md, section 7).
        Our range is junk here, as before the copy, and section 4 is not marked ready."""
        junk = bytes([0xa5]) * (int(self.r['loaded_to']) - ba.LO)
        for ready in (0x1, 0x7, 0x3f7):
            self.same_as_stock([c for c in self.EVERY if ba.HOOKS[c[0]].addr < ba.SECTION_4 and c[0] != 'half'],
                               [{'poke': [ba.LO, junk.hex()]}, {'poke': [ba.READY, words(ready)]}])

    def test_no_stabiliser_command_can_be_sent_by_this_build(self):
        """Every call and jump out of our code goes to a routine on this list, and none of them is the stabiliser's."""
        listing = subprocess.run([emu.TOOLS / 'binutils/objdump', '-d', self.image.with_name('probe.elf')],
                                 capture_output=True, text=True, check=True).stdout
        out = {int(x, 16) for x in re.findall(r'\t(?:calls?|jmp|bra)\s+(?:0x)?([0-9a-f]{8})', listing)}
        out = {x for x in out if not ba.LO <= x < ba.HI}
        self.assertFalse(re.search(r'\t(?:calls|jmp)\s+\(a', listing), 'a jump through a register')
        # (the gates in section 1 hold nothing but the ready test, the camera's own calls and our entries: build_astro.py)
        allowed = {0x608d4d22, 0x608d4eb7, 0x608d4da9, 0x608d4d2b, 0x60024068, 0x60075f73, 0x60075fbc, 0x60dd92e0, 0x6004da3f,
                   0x60030899, 0x60031581, 0x6007d59f}
        for h in self.r['hooks'].values():                          # the camera's own call at each site, and the way back
            site = next(s for s in ba.HOOKS.values() if hex(s.addr) == h['site'])
            allowed |= {int(h['chained_to'], 16), site.addr + len(site.stock)}
        self.assertEqual({hex(x) for x in out - allowed}, set())

    # --- what it logs

    def test_the_shutter(self):
        self.assertEqual(self.events(('shut', shut(24)), ('curt', curt(0x80000)), ('curt', curt(0x20000)), ('curt', curt(0x40000)),
                                     ('shut', shut(24, 1)), ('curt', curt(0x20000, 144, 1)), ('curt', curt(0x40000, 144, 1)), ('shut', shut(3))),
                         [('shutter', 24, 1234), ('curtain', 0x20000, 144), ('curtain', 0x40000, 144), ('measured', 144, 987654),
                          ('shutter', 1 << 16 | 24, 1234), ('curtain', 0x20000, 1 << 16 | 144), ('curtain', 0x40000, 1 << 16 | 144),
                          ('measured', 1 << 16 | 144, 987654)])

    def test_the_steps_and_the_stabiliser(self):
        self.assertEqual(self.events(('step', step(0x10000040, 0x101)), ('send', send(12, 0x000afffb)), ('reply', reply(12, 0, 0x000afffb)),
                                     ('send', send(20)), ('reply', reply(20, 5, 7, 8, 9))),
                         [('step', 0x10000040, 0x101), ('is send', 12 << 16, 0x000afffb), ('is reply', 12 << 16, 0x000afffb),
                          ('is reply', 20 << 16 | 5, 7), ('is more', 8, 9)])

    def test_the_frame_combining(self):
        self.assertEqual(self.events(('pair', PAIR), ('gnd', GND)),
                         [('pair in', 0x1111, 0x2222), ('pair out', 0x3333, 5208 << 16 | 3912),
                          ('gnd in', 0xa8000000, 0xaa000000), ('gnd out', 0xac000000, 0x00100207)])

    def test_the_end_of_the_exposure(self):
        got = self.events(('over', OVER), ('lover', OVER))
        self.assertEqual([(k, a >> 16) for k, a, _ in got], [('over', 0), ('over', 1)])

    def test_status_answers_cannot_fill_the_log(self):
        got = self.events(*[('reply', reply(18, 0, n)) for n in range(130)])
        first = [b for k, _, b in got if k == 'is reply']
        self.assertEqual(first, list(range(8)) + [64, 128])

    def log_after(self, *steps):
        """The log at the end of these steps, whole, or None."""
        _, _, card = emu.sites(self.image, emu.card_with(self.tmp, 'ASTRO.CFG', CFG), self.tmp, list(steps), self.sym['at_writer'])
        raw = emu.read_file(card, self.tmp, 'ASTRO.TXT')
        return raw and readlog.parse(raw, ID)

    def key(self, word):
        return self.enter('half', dict(HALF, mem=[[at(REC), words(word)]]))

    def test_every_source_of_the_shutter_button(self):
        """The camera knows three pairs, in byte 2 of the event: 0 and 1, 4 and 5, 7 and 8 (its table at 0x60624d1c)."""
        for down, up in ((0, 1), (4, 5), (7, 8)):
            with self.subTest(source=down):
                w = [0x02000000 | b << 16 | low for b, low in ((down, 0x100), (down, 0x101), (up, 0x101), (up, 0x100))]
                r = self.log_after(*map(self.key, w), {'wait': 2500})
                self.assertIsNotNone(r)
                self.assertEqual([(e['kind'], e['a'], e['b']) for e in r['events'] if e['kind'] != 'tilt'],
                                 list(zip(('half', 'full', 'full up', 'release'), w, (1, 1, 1, 1))))
                self.assertEqual(r['presses'], 1)

    def test_the_log_is_written_even_when_events_never_stop(self):
        busy = [x for n in range(30) for x in (self.enter('send', send(12, n)), {'wait': 500})]
        r = self.log_after({'key': 's1'}, *busy)
        self.assertIsNotNone(r)
        self.assertEqual(r['problems'], [])
        self.assertGreater(sum(e['kind'] == 'is send' for e in r['events']), 15)

    def test_the_camera_saying_it_is_over_ends_the_wait_too(self):
        """Live opens the curtain (22) and is broken off: no curtain event follows."""
        self.assertEqual([k for k, _, _ in self.events(('shut', shut(22)), ('lover', OVER))], ['shutter', 'over'])

    def test_a_half_press_starts_the_count_of_status_answers_again(self):
        ask = [self.enter('reply', reply(18, 0, n)) for n in range(20)]
        r = self.log_after({'key': 's1'}, *ask, {'key': 's1'}, *ask, {'wait': 2500})
        self.assertEqual([e['b'] for e in r['events'] if e['kind'] == 'is reply'], list(range(8)) * 2)

    def test_no_write_during_an_exposure(self):
        self.assertEqual([k for k, _, _ in self.events(('shut', shut(24)), ('curt', curt(0x20000)), ('curt', curt(0x40000)))],
                         ['shutter', 'curtain', 'curtain', 'measured'])
        got = self.events(('shut', shut(24)), ('curt', curt(0x20000)), wait=4000)
        self.assertEqual(got, None if got is None else [])            # nothing of the open exposure is on the card

    def test_silent_shutter_steps_hold_the_writer_too(self):
        got = self.events(('step', step(0x10100000, 2)), wait=4000)
        self.assertEqual(got, None if got is None else [])
        self.assertEqual(len(self.events(('step', step(0x10100000, 2)), ('step', step(0x11000000, 2)))), 2)

    def test_the_tilt_is_logged_with_each_half_press(self):
        out, _, card = emu.sites(self.image, emu.card_with(self.tmp, 'ASTRO.CFG', CFG), self.tmp, [{'key': 's1'}, {'wait': 2500}], self.sym['at_writer'])
        r = readlog.parse(emu.read_file(card, self.tmp, 'ASTRO.TXT'), ID)
        self.assertEqual([e['kind'] for e in r['events']][:3], ['half', 'tilt', 'release'])

    def test_a_shot_of_the_emulator(self):
        """The three places om-emu does reach at a full press: its camera program ends the still, then sets the IS mode."""
        out, _, card = emu.sites(self.image, emu.card_with(self.tmp, 'ASTRO.CFG', CFG), self.tmp, [{'key': 's2'}, {'wait': 5000}], self.sym['at_writer'])
        r = readlog.parse(emu.read_file(card, self.tmp, 'ASTRO.TXT'), ID)
        self.assertEqual((r['presses'], r['problems']), (1, []))
        kinds = [e['kind'] for e in r['events']]
        self.assertEqual([k for k in kinds if k != 'tilt'], ['half', 'full', 'full up', 'release', 'over', 'is send', 'is reply'])
        self.assertEqual(kinds.count('tilt'), 2)                      # at the half-press and at the end of the exposure

    def test_start_up_loads_every_byte_and_starts_no_task(self):
        for tokens, tasks in (('menu wait:2000', []), ('s1 wait:500', [self.sym['at_writer']])):
            card = emu.card_with(self.tmp, 'ASTRO.CFG', CFG)
            self.assertEqual(emu.patch_audit(self.image, card, tokens), ([], tasks), tokens)

    def test_no_config_no_log(self):
        self.assertIsNone(self.events(('shut', shut(24)), ('send', send(12, 1)), ('curt', curt(0x40000)), cfg=None))

    def test_before_the_first_half_press_nothing_is_kept(self):
        self.assertIsNone(self.events(('shut', shut(24)), ('curt', curt(0x40000)), press=False))


if __name__ == '__main__':
    unittest.main()
