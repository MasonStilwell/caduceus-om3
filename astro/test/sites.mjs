// Runs a build in om-emu and enters the camera's code at chosen places with chosen registers: for hook sites that the
// emulator never reaches by itself (it takes no real still). Used by astro/test/emu.py.
//   OM_EMU_MODEL=E147 node sites.mjs EMU_DIR IMAGE CARD.omsd OUT.json SAVED.omsd STEPS.json
// STEPS: a list of
//   {"key": "s1"}            press and release        {"wait": MS}
//   {"call": {...}}          om-emu's debugger call (src/debug/call.mjs): fn, entry, stops, regs, frame, sp, mem, read ...
//   {"poke": [ADDR, "hex"]}  {"read": [ADDR, LEN]}
// OUT: the answers of the calls and reads, in order. WATCH=hex,hex...: also "hits", each time the camera's own run gets
// to one of them.
import fs from 'node:fs';
import zlib from 'node:zlib';
import { createHash } from 'node:crypto';
const [EMU, IMAGE, CARD, OUT, SAVED, STEPS] = process.argv.slice(2);
const { expandImage } = await import(EMU + '/src/fw/expand.mjs');
const { loadBlock } = await import(EMU + '/bin/run.mjs');
const { Player } = await import(EMU + '/src/lab/player.mjs');
const { PLAYER_PARSER } = await import(EMU + '/scenarios/session_replay.mjs');
const { cardFromImage, cardImage } = await import(EMU + '/src/lab/sdcard.mjs');
const { Debugger } = await import(EMU + '/src/debug/debugger.mjs');
const { callSpec, runCall } = await import(EMU + '/src/debug/call.mjs');
if (process.env.OM_WORKER_ENTRY) {                      // our own task: the lab starts only the entries it knows
  const app = await import(EMU + '/src/lab/camapp.mjs');
  app.CA_TASK_ENTRIES.push((parseInt(process.env.OM_WORKER_ENTRY, 16) - 0x60021020 + 0x50000000) >>> 0);
}
const bytes = (f) => new Uint8Array(fs.readFileSync(f));
let slot = cardFromImage(bytes(CARD));
const env = { rom: expandImage(bytes(IMAGE)), resBlock: loadBlock(), createHash, card: { open: () => slot, save: (x) => { slot = x; } },
  deflate: (b, l) => new Uint8Array(zlib.deflateSync(b, { level: l })), inflate: (b) => new Uint8Array(zlib.inflateSync(b)) };
const player = new Player({ ...PLAYER_PARSER, no_browser: true, idle: 'off', a15: 'on', out: '<out>', no_wait_on_error: true, device: 'tft' },
  { ...env, wallClock: () => performance.now() / 1000 });
player.open_session();
const s = player.session, lab = s.lab, out = [], hits = [];
const idle = (ms) => s.idle_slice(lab.lab_time() + ms * 1e6);
idle(1500);
const watch = (process.env.WATCH || '').split(',').filter(Boolean).map((x) => parseInt(x, 16) >>> 0);
let step = -1;
if (watch.length) {
  const w = Debugger.attach(lab.sim, { lab });
  w.traceExec((r) => { if (hits.length < 5000) { const g = w.regs(); hits.push({ step, pc: r.pc >>> 0, regs: Object.fromEntries(Object.entries(g).map(([k, v]) => [k, v >>> 0])) }); } }, { pcs: watch });
}
for (const q of JSON.parse(fs.readFileSync(STEPS, 'utf8'))) {
  step++;
  if (q.key) { s.key(q.key, 'down'); s.camapp.pump(); idle(150); s.key(q.key, 'up'); s.camapp.pump(); idle(300); }
  else if (q.wait) idle(q.wait);
  else {
    const dbg = Debugger.attach(lab.sim, { lab });
    if (q.poke) dbg.write(q.poke[0], Uint8Array.from(Buffer.from(q.poke[1], 'hex')));
    else if (q.read) out.push(Buffer.from(dbg.read(q.read[0], q.read[1])).toString('hex'));
    else out.push(runCall(lab, dbg, callSpec(q.call)));
  }
}
fs.writeFileSync(OUT, JSON.stringify({ out, hits }));
if (s.storage) fs.writeFileSync(SAVED, cardImage(s.storage.card));
