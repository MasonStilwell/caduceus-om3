"""P0 in the emulator: a half-press gives the build ID and a counter, the log only runs when the card asks for it, and
nothing of ours starts at switch-on. Emulator only: a camera pass needs the OM-3.

Run: . ~/om3-work/env.sh; python3 -m unittest astro/test/test_probe0.py
"""
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import emu  # noqa: E402

if emu.READY:
    import build_astro as ba
    import readlog

ID = 'astro-p0-1'
CFG = f'{ID}\r\nlog=on\r\n'.encode()
WAIT = ' '.join(['wait'] * 4)         # past the writer's quiet second
THREE = f's1 s1 s1 {WAIT}'


class Probe0:
    """The same checks on each base."""
    base = None

    @classmethod
    def setUpClass(cls):
        if not (emu.READY and cls.base.is_file()):
            raise unittest.SkipTest('no firmware workspace')
        cls.dir = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.dir.cleanup)
        cls.r = ba.build(cls.base, emu.ROOT / 'astro/src/probe0.s', ID, Path(cls.dir.name) / 'build', emu.TOOLS)
        cls.sym = {k: int(v, 16) for k, v in cls.r['symbols'].items()}

    def setUp(self):
        t = tempfile.TemporaryDirectory(dir=self.dir.name)
        self.addCleanup(t.cleanup)
        self.tmp = t.name

    def play(self, cfg, tokens, tag='run', card=None):
        card = card or emu.card_with(self.tmp, 'ASTRO.CFG', cfg)
        s = emu.session(Path(self.dir.name) / 'build', card, self.tmp, tokens,
                        watch=(emu.HALF, emu.TASK_START, self.sym['at_half'], self.sym['at_writer']), task=self.sym['at_writer'], tag=tag)
        s['log'] = emu.read_file(s['card'], self.tmp, 'ASTRO.TXT')
        s['at'] = {}
        for h in s['raw']['hits']:
            s['at'].setdefault(int(str(h['pc']), 16) if isinstance(h['pc'], str) else h['pc'], []).append(h)
        return s

    def counter(self, n):
        return f"expect:mem:{self.sym['at_presses']:x}={n:02x}000000"

    def off(self, cfg):
        s = self.play(cfg, f"{THREE} {self.counter(3)}")
        self.assertEqual(emu.read_file(s['card'], self.tmp, 'ASTRO.CFG'), cfg)      # the card can be read back
        self.assertIsNone(s['log'])
        self.assertNotIn(self.sym['at_writer'], s['at'], 'the writer task ran with the log off')

    def test_the_log_has_the_build_id_and_counts_each_half_press(self):
        s = self.play(CFG, f"{THREE} {self.counter(3)}")
        r = readlog.parse(s['log'], ID)
        self.assertEqual(r['problems'], [])
        self.assertEqual((r['base'], r['presses'], r['writes']), (self.r['base'], 3, 1))
        self.assertEqual([(e['kind'], e['b']) for e in r['events']],
                         [(k, n) for n in (1, 2, 3) for k in ('half', 'release')])

    def test_a_shot_counts_as_one_half_press(self):
        r = readlog.parse(self.play(CFG, f's2 {WAIT} {self.counter(1)}')['log'], ID)
        self.assertEqual([(e['kind'], e['b']) for e in r['events']], [('half', 1), ('full', 1), ('full up', 1), ('release', 1)])

    def test_later_presses_are_added(self):
        r = readlog.parse(self.play(CFG, f'{THREE} s1 {WAIT}')['log'], ID)
        self.assertEqual((len(r['events']), r['presses'], r['writes'], r['problems']), (8, 4, 2, []))

    def test_no_config_no_log(self):
        self.off(None)

    def test_a_config_for_another_build_is_ignored(self):
        self.off(b'astro-p0-10\r\nlog=on\r\n')

    def test_a_config_that_does_not_ask_for_the_log_is_ignored(self):
        self.off(f'{ID}\r\nlog=off\r\n'.encode())

    def test_a_damaged_config_is_ignored(self):
        self.off(b'\xff' * 5000)

    def test_an_empty_config_is_ignored(self):
        self.off(b'')

    def test_nothing_of_ours_runs_before_the_first_half_press(self):
        s = self.play(CFG, f'menu {WAIT} menu wait')
        self.assertNotIn(self.sym['at_half'], s['at'])
        self.assertNotIn(self.sym['at_writer'], s['at'])
        self.assertIsNone(s['log'])

    def test_a_full_list_counts_what_it_lost(self):
        full = f"poke:{self.sym['al_mem']:x}+0*=fe000000"          # CPU 0's list: 254 of 255
        r = readlog.parse(self.play(CFG, f's1 {WAIT} {full} s1 s1 {WAIT}')['log'], ID)
        self.assertEqual(len(r['events']), 255)
        self.assertIn('3 events lost: the list was full', r['problems'])

    def test_what_changes_is_never_reached_through_the_cache(self):
        listing = subprocess.run([emu.TOOLS / 'binutils/objdump', '-d', Path(self.dir.name) / 'build/probe.elf'],
                                 capture_output=True, text=True, check=True).stdout
        cached = [hex(a) for a in (int(x, 16) for x in re.findall(r'\((?:0x)?(60a[bc][0-9a-f]{4})', listing))
                  if ba.LO <= a < ba.HI]
        self.assertEqual(cached, [])
        self.assertRegex(listing, r'\((?:0x)?a0a[bc][0-9a-f]{4}')


class OnStock(Probe0, unittest.TestCase):
    base = emu.STOCK

    def test_start_up_loads_every_byte_and_starts_no_task(self):
        for tokens, tasks in (('menu wait:2000', []), ('s1 wait:500', [self.sym['at_writer']])):
            card = emu.card_with(self.tmp, 'ASTRO.CFG', CFG)
            self.assertEqual(emu.patch_audit(Path(self.dir.name) / 'build/main.bin', card, tokens), ([], tasks), tokens)


class OnCaduceus(Probe0, unittest.TestCase):
    base = emu.RELEASE


if __name__ == '__main__':
    unittest.main()
