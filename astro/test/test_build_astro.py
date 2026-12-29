"""build_astro.py: what it places, and above all what it refuses.

Needs the firmware workspace (~/om3-work, or $OM3_WORK) with the official 1.1 file; the combined-build tests also need
the released v0.42.1 package made by firmware/patch.py. Without them the tests skip.

Run: ~/om3-work/venv/bin/python -m unittest astro/test/test_build_astro.py
"""
import os
import struct
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'astro'), str(ROOT / 'firmware')]
WORK = Path(os.environ.get('OM3_WORK', Path.home() / 'om3-work'))
STOCK = WORK / 'stock/OLY_E_147_1100_0000_0000.BIN'
RELEASE = WORK / 'rel-v0.42.1/card/DCOLYMP/E1479999.BIN'
TOOLS = WORK / 'toolchain/build'
IDLE = ROOT / 'astro/test/idle.s'

try:
    import numpy  # noqa: F401  (oe_container needs it)
    READY = STOCK.is_file() and (TOOLS / 'gas/as-new').is_file()
except ImportError:
    READY = False
if READY:
    import build_astro as ba
    import oe_container as oc


def u32(m, a):
    return struct.unpack_from('<I', m, a - ba.MAIN)[0]


@unittest.skipUnless(READY, 'no firmware workspace')
class Refusals(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.stock = oc.parse(STOCK.read_bytes())[0]['dec']

    def setUp(self):
        self.m = bytearray(self.stock)

    def test_an_unknown_base_is_refused(self):
        raw = bytearray(STOCK.read_bytes())
        raw[5000] ^= 1
        with self.assertRaisesRegex(ba.Refuse, 'not a known base'):
            ba.read_base(bytes(raw))

    def test_a_base_that_already_uses_the_range_is_refused(self):
        self.m[ba.LO + 100 - ba.MAIN] = 0
        with self.assertRaisesRegex(ba.Refuse, 'range is in use'):
            ba.place(self.m, b'\x00' * 16)

    def test_a_base_loaded_past_our_start_is_refused(self):
        struct.pack_into('<I', self.m, ba.END_WORD - ba.MAIN, ba.LO + 0x800)
        with self.assertRaisesRegex(ba.Refuse, 'loads section 4'):
            ba.place(self.m, b'\x00' * 16)

    def test_changed_loader_code_is_refused(self):
        self.m[ba.END_WORD - 2 - ba.MAIN] ^= 1
        with self.assertRaisesRegex(ba.Refuse, 'loader'):
            ba.place(self.m, b'\x00' * 16)

    def test_code_larger_than_the_reservation_is_refused(self):
        with self.assertRaisesRegex(ba.Refuse, 'too large'):
            ba.place(self.m, b'\x00' * (ba.HI - ba.LO + 1))

    def test_an_unexpected_hook_site_is_refused(self):
        site = ba.HOOKS['half']
        self.m[site.addr - ba.MAIN] ^= 0xff
        with self.assertRaisesRegex(ba.Refuse, 'hook site'):
            ba.read_site(self.m, site)

    def test_a_jump_to_somewhere_unknown_is_refused(self):
        site = ba.HOOKS['half']
        self.m[site.addr - ba.MAIN:site.addr - ba.MAIN + 5] = b'\xdc' + struct.pack('<i', 0x40)
        with self.assertRaisesRegex(ba.Refuse, 'hook site'):
            ba.read_site(self.m, site)

    def test_a_probe_with_an_unresolved_name_is_refused(self):
        with tempfile.TemporaryDirectory() as d:
            src = Path(d) / 'bad.s'
            src.write_text(IDLE.read_text().replace(' ret ', ' jmp nowhere\n ret '))
            with self.assertRaisesRegex(ba.Refuse, 'nowhere'):
                ba.build(STOCK, src, 'bad', Path(d) / 'out', TOOLS)


@unittest.skipUnless(READY, 'no firmware workspace')
class Builds(unittest.TestCase):
    def built(self, base):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        out = Path(d.name) / 'out'
        report = ba.build(base, IDLE, 'idle-1', out, TOOLS)
        return report, oc.parse(base.read_bytes()), oc.parse((out / 'E1479999.BIN').read_bytes()), out

    def check(self, base):
        report, old, new, out = self.built(base)
        self.assertTrue(all(c['checksum_ok'] for c in new))
        self.assertTrue(all(a['dec'] == b['dec'] for a, b in list(zip(old, new))[1:]), 'another component changed')
        a, b = old[0]['dec'], new[0]['dec']
        end = report['loaded_to']
        site = ba.HOOKS['half'].addr                                # idle.s has this hook only, and it needs no gate
        allowed = [(ba.LO, end), (ba.END_WORD, ba.END_WORD + 4), (site, site + 5)]
        for i in range(0, len(a), 4096):
            if a[i:i + 4096] != b[i:i + 4096]:
                for k in range(i, min(i + 4096, len(a))):
                    if a[k] != b[k]:
                        self.assertTrue(any(lo <= k + ba.MAIN < hi for lo, hi in allowed), hex(k + ba.MAIN))
        self.assertEqual(u32(b, ba.END_WORD), end)
        self.assertTrue(ba.LO < end <= ba.HI and end % 0x800 == 0)
        self.assertLessEqual(end - ba.LO, 0x800)                    # nothing more than the page in use is loaded
        self.assertEqual((out / 'main.bin').read_bytes(), b)
        self.assertEqual(b[site - ba.MAIN], 0xdc)                   # jmp into our range
        self.assertTrue(ba.LO <= site + u32(b, site + 1) - (1 << 32) * (u32(b, site + 1) >> 31) < end)
        return report

    def test_a_probe_on_stock(self):
        self.assertEqual(self.check(STOCK)['base'], 'stock 1.1')

    @unittest.skipUnless(RELEASE.is_file(), 'no v0.42.1 package')
    def test_a_combined_build_on_v0_42_1(self):
        report = self.check(RELEASE)
        self.assertEqual(report['base'], 'Caduceus v0.42.1')
        self.assertEqual(report['hooks']['half']['chained_to'], '0x6031e93c')     # Caduceus's own handler still runs

    def test_every_hook_site_is_as_we_know_it_on_each_base(self):
        for base in (STOCK, RELEASE):
            if base.is_file():
                m = oc.parse(base.read_bytes())[0]['dec']
                for name, site in ba.HOOKS.items():
                    with self.subTest(base=base.name, site=name):
                        self.assertIn(ba.read_site(m, site)[0], ('call', 'jmp'))

    def test_a_long_call_is_replaced_whole(self):
        site = ba.HOOKS['step']
        self.assertEqual((site.stock[0], len(site.stock)), (0xdd, 7))
        with tempfile.TemporaryDirectory() as d:
            src = Path(d) / 'step.s'
            src.write_text(IDLE.read_text().replace('at_half', 'at_step'))
            r = ba.build(STOCK, src, 'step-1', Path(d) / 'out', TOOLS)
            m = (Path(d) / 'out/main.bin').read_bytes()
        at = site.addr - ba.MAIN
        entry = int(r['symbols']['at_in_step'], 16)
        self.assertEqual(m[at:at + 7], b'\xdc' + struct.pack('<i', entry - site.addr) + b'\xcb\xcb')      # jmp, nop, nop
        self.assertEqual(int(r['symbols']['at_back_step'], 16), site.addr + 7)
        self.assertEqual(r['hooks'], {'step': {'site': hex(site.addr), 'chained_to': hex(site.addr + struct.unpack('<i', site.stock[1:5])[0])}})

    def test_no_hook_jumps_ahead_of_the_start_up_loader(self):
        """The loader copies section 1, 2, 3, 4 in that order while section 1's code already runs. Our code is in section 4:
        a hook before it goes through a gate in section 1, or says in HOOKS why it is never reached that early."""
        for base in (STOCK, RELEASE):
            if not base.is_file():
                continue
            with tempfile.TemporaryDirectory() as d:
                r = ba.build(base, ROOT / 'astro/src/probe1.s', 'astro-p1-1', Path(d) / 'out', TOOLS)
                m = (Path(d) / 'out/main.bin').read_bytes()
            old = oc.parse(base.read_bytes())[0]['dec']
            self.assertEqual(u32(m, 0x60045e84), 0x6031f000)                    # what the loader copies of section 1
            self.assertLess(ba.GATE_LO + r['gate_bytes'], 0x6031f000)
            self.assertEqual(set(old[ba.GATE_LO - ba.MAIN:0x6031f000 - ba.MAIN]), {0xff})
            for name, h in r['hooks'].items():
                site = ba.HOOKS[name]
                to = site.addr + struct.unpack_from('<i', m, site.addr - ba.MAIN + 1)[0]
                with self.subTest(base=r['base'], site=name):
                    if site.addr >= ba.SECTION_4 or site.never_early:
                        self.assertTrue(ba.LO <= to < ba.HI, hex(to))
                    else:
                        self.assertTrue(ba.GATE_LO <= to < ba.GATE_LO + r['gate_bytes'], hex(to))
            self.assertEqual([n for n in r['hooks'] if ba.HOOKS[n].never_early], ['half'])

    def test_a_base_that_uses_the_gates_place_is_refused(self):
        m = bytearray(oc.parse(STOCK.read_bytes())[0]['dec'])
        m[ba.GATE_LO + 3 - ba.MAIN] = 0
        with self.assertRaisesRegex(ba.Refuse, 'gates'):
            ba.place_gates(m, b'\x00' * 16)

    def test_the_same_source_gives_the_same_package(self):
        self.assertEqual(self.built(STOCK)[0]['package_sha256'], self.built(STOCK)[0]['package_sha256'])


if __name__ == '__main__':
    unittest.main()
