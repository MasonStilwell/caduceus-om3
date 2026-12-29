"""Runs a built probe in om-emu and reads what it left on the card. Emulator only: it shows no still-capture timing and
no stabiliser. Needs the firmware workspace (~/om3-work or $OM3_WORK); see research/README.md.
"""
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
WORK = Path(os.environ.get('OM3_WORK', Path.home() / 'om3-work'))
STOCK = WORK / 'stock/OLY_E_147_1100_0000_0000.BIN'
RELEASE = WORK / 'rel-v0.42.1/card/DCOLYMP/E1479999.BIN'
TOOLS = WORK / 'toolchain/build'
CARD = WORK / 'card-blank.omsd'
EMU = WORK / 'om-emu/emu'
CARD_TOOLS = ROOT / 'tools/emulator'
READY = STOCK.is_file() and (TOOLS / 'gas/as-new').is_file() and CARD.is_file() and (EMU / 'bin/run.mjs').is_file()
try:
    import numpy  # noqa: F401  (oe_container needs it)
except ImportError:
    READY = False
sys.path[:0] = [str(ROOT / 'astro'), str(ROOT / 'astro/tools'), str(ROOT / 'firmware')]

HALF = 0x60415216                    # the camera's shutter-event site, in the HLS_EVENT task
TASK_START = 0x60030899              # the stock sdl_task_start


def run(cmd, env=None):
    r = subprocess.run([str(c) for c in cmd], capture_output=True, text=True, env={**os.environ, **(env or {})})
    if r.returncode:
        raise RuntimeError(f'{cmd[0]} {cmd[1]}: {(r.stderr or r.stdout)[-2000:]}')
    return r.stdout


def card_with(tmp, name, data):
    """The blank card with OM3MOD/NAME holding data (None: the blank card)."""
    if data is None:
        return CARD
    f, out = Path(tmp) / name, Path(tmp) / f'{name}.omsd'
    f.write_bytes(data)
    run([sys.executable, CARD_TOOLS / 'card_add_file.py', CARD, out, f, 'OM3MOD', name])
    return out


def session(build, card, tmp, tokens, watch=(), task=None, tag='run'):
    """One play session from switch-on. -> dict(steps, hits, card): the emulator's step log, watched addresses, card."""
    out, saved = Path(tmp) / f'{tag}.json', Path(tmp) / f'{tag}.omsd'
    env = {'OM_EMU_MODEL': 'E147', 'WBOOT': '1', 'WATCH': ','.join(f'{a:x}' for a in watch)}
    if task:
        env['OM_WORKER_ENTRY'] = f'{task:x}'
    run(['node', CARD_TOOLS / 'session_ed1.mjs', EMU, Path(build) / 'main.bin', card, out, saved, tokens], env)
    d = json.loads(out.read_text())
    return dict(raw=d, card=saved)


def read_file(card, tmp, name):
    """OM3MOD/NAME from a card image, or None when the folder does not list it. Any other failure raises."""
    tool = [sys.executable, CARD_TOOLS / 'card_get_file.py', card]
    stem, ext = name.split('.')
    listed = [line.split()[:2] for line in run(tool).splitlines()]
    if [stem, ext] not in listed:
        return None
    out = Path(tmp) / f'got-{name}'
    run([*tool, f'OM3MOD/{name}', out])
    return out.read_bytes()


def sites(image, card, tmp, steps, task=None, watch=(), tag='sites'):
    """A session of sites.mjs. -> its answers in order, the watched places reached, the card."""
    todo, out, saved = (Path(tmp) / f'{tag}.{x}' for x in ('steps', 'json', 'omsd'))
    todo.write_text(json.dumps(steps))
    env = {'OM_EMU_MODEL': 'E147', 'WATCH': ','.join(f'{a:x}' for a in watch)}
    if task:
        env['OM_WORKER_ENTRY'] = f'{task:x}'
    run(['node', Path(__file__).with_name('sites.mjs'), EMU, image, card, out, saved, todo], env)
    d = json.loads(out.read_text())
    return d['out'], d['hits'], saved


def patch_audit(image, card, tokens):
    """om-emu's own audit of a stock-based build: (changed bytes that the camera's start-up does not load, the entries of
    our tasks that started). session.mjs writes the card back: give it one of your own."""
    out = run(['node', EMU / 'bin/session.mjs', '--model', 'E147', '--main', image, '--card', card, *tokens.split()])
    a = json.loads([line for line in out.splitlines() if line.strip()][-1])['patch_audit']
    return a['unloaded'], [int(t, 16) + 0x10021020 for t in a['tasks']]
