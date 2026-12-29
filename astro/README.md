# Star tracker for the OM-3

> **Status, 2026-12-29: emulator only. Nothing here has been on a camera.** P0 and P1 are built and pass in the emulator.
> They only watch: neither can move the sensor. P2, the first build that would move it, is not written, and one of its
> safety conditions is still open (see [Next](#next)).

The goal: during a long exposure the camera moves its sensor with the stars, so they stay points. For landscapes it then
joins that sky with a second, untracked exposure of the ground.

| File | What it is |
|---|---|
| [The spec](../docs/superpowers/specs/2026-12-02-astrotracer-phase1-design.md) | The plan, the safety conditions and what each probe has to show |
| [NOTES.md](NOTES.md) | The lab notebook: what we know about the camera, and how |
| `build_astro.py` | Puts one probe into the official 1.1 firmware or into Caduceus v0.42.1. Refuses anything it does not know |
| `src/` | The probes (`probe0.s`, `probe1.s`) and their card log (`alog.s`) |
| `tools/readlog.py` | Reads a probe's log and says when it is not evidence |
| `tools/startrack.py` | How the stars move across the sensor |
| `tools/measure.py` | Measures shift, rotation and trailing in test photos |
| `test/` | Tests. Those of the probes run the camera's firmware in om-emu |

## Build and test

The workspace (`~/om3-work`) comes from `research/setup.sh`; [NOTES.md](NOTES.md) section 10 has what a Mac needs besides.

```bash
. ~/om3-work/env.sh
python3 astro/build_astro.py --base "$OM3_STOCK" --src astro/src/probe0.s --id astro-p0-1 --out ~/om3-work/astro-p0
for t in astro/test/test_*.py; do python3 $t; done
```

All tests take about 20 minutes. The checks of `startrack.py` against astropy skip themselves unless astropy is installed
(`python3 -m venv ~/om3-work/astro-venv`, then `pip install astropy numpy` in it, and run those two test files with its
Python). The build is `~/om3-work/astro-p0/E1479999.BIN`. It contains OM's firmware: never commit or
share it.

## On the camera

Mason flashes. Read "Before the first flash and before each probe" in the spec first: stock reference shots, a full battery, and a
labeled restore card with the official firmware.

1. Copy the build to `DCOLYMP/E1479999.BIN` on the card (never the card's root). Compare its sha256 with the one in NOTES.md,
   section 10.
2. Flash it as in the [install guide](../docs/INSTALL.md). Time switch-on to the first picture, against stock.
3. **Log off:** without `OM3MOD/ASTRO.CFG`, shoot as usual. Nothing may differ from stock.
4. **Log on:** put `OM3MOD/ASTRO.CFG` on the card, two lines: the build's id (`astro-p0-1` or `astro-p1-1`) and `log=on`.
   Switch on, shoot one test, wait three seconds with the button up, switch off.
5. Copy `OM3MOD/ASTRO.TXT` to the computer and read it:

   ```bash
   python3 astro/tools/readlog.py ASTRO.TXT --build astro-p0-1
   ```

   A line `NOT EVIDENCE` means: do that test again. Check that the number of half-presses is yours. Then delete `ASTRO.TXT` from
   the card, so that the next test cannot leave you the old file.

For P0 use short exposures only: it does not know when one is running, and writes a second after you let go.

**P0 passes** when each half-press adds one, the build id is right, and shooting is normal with the log on and off. A photo is one
half-press. **P1:** the list of tests is in NOTES.md, section 9.

## Next

1. Camera: the stock reference shots, then P0, then P1.
2. P1's log answers the open safety question: does the camera itself release the sensor when an exposure ends? The
   stabiliser's controller has no time limit that we could find. Without an independent stop, P2 stays off the camera.
3. Then P2, with its bounds taken from P1's results.
