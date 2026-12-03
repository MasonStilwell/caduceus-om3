# In-camera star tracker for the OM-3: first spec (workspace, IS research, sensor-drift probe)

Status: design approved 2026-12-02. Nothing built, nothing camera-tested.

## Goal

An in-camera star tracker for the OM-3 (firmware 1.1), in the spirit of Pentax's Astrotracer: during a long
exposure the camera moves the sensor (IBIS) so that stars stay points.

Target use: wide-field Milky Way / landscape astro, about 8–25 mm, exposures of about 30 s – 2 min.

## Decisions so far

| Question | Decision |
|---|---|
| Camera | OM-3 on firmware 1.1 (the body this repo supports) |
| Who does the work | Mason does most of the reverse engineering and assembly; Claude guides and pairs |
| Camera risk | Probes may go on the camera as soon as they build; the official 1.1 file is kept on hand to restore. The emulator smoke check still runs before each flash (seconds, catches start-up freezes) |
| Orientation inputs | v1: latitude and azimuth typed in by hand, tilt from the accelerometer, focal length from the lens. v2: measure star drift from short test frames |
| Where it lives | A tracker-only build in this fork first; kept separable so it can later be merged with upstream's features and offered upstream |
| How the sensor is moved | A: command the sensor's target position directly (main). B: fake gyro rate into the stabiliser (second). C: in-camera stacking of short frames (fallback, no IS control) |

## Phases

1. **Workspace.** `research/setup.sh PATH` with Mason's own `OLY_E_147_1100_0000_0000.BIN` (toolchain, decoded
   firmware, om-emu, card image).
2. **Find the IS controls** (research only, nothing flashed).
3. **Sensor-drift probe** (the make-or-break test).
4. Tracker v1 (astronomy maths, hand-entered latitude / azimuth, menu): **its own spec**, written after phase 3.
5. Tracker v2 (star-drift measurement): its own spec.

This spec covers phases 1–3.

### Success criterion for this spec

On Mason's camera, a probe build moves the sensor at a set rate during a 30 s exposure: a stationary scene shows a
straight smear whose length matches the commanded movement within about 10 %, the camera behaves normally afterwards,
and the sensor's travel limit is measured.

## Section 1: build layout

Branch `feature/astrotracer`, cut from upstream `main`. All new files; no changes to upstream files.

```
astro/
  README.md          status banner (camera-tested / emulator only / analysis)
  build_astro.py     tracker-only build: stock 1.1 -> E1479999.BIN
                     reuses firmware/oe_container.py (parse / encode); its own HOOKS table with the stock bytes
                     checked at each site; the same stock / decoded-main SHA-256 asserts as firmware/build.py
  src/astro.ld       linker script: code from 0x60f49800 (section 6 extension, camera-proven by GX2 / GX3);
                     raises the loader's end word 0x60045e9c as firmware/build.py does
  src/probe*.s       one source file per probe
  src/alog.s         small card log -> OM3MOD/ASTRO.TXT, using the camera-proven file calls in research/NOTES.md
                     (fopen 0x608d4d22, fwrite 0x608d4da9, fclose 0x608d4d2b)
  NOTES.md           this feature's lab notebook, with upstream's status words
  tools/measure.py   photo analysis for P2 / P3 (offset, rotation, smear length)
  test/              emulator smoke check if upstream's tests cannot run on a tracker-only build
```

- The code goes at 0x60f49800 even though a tracker-only build has the space to itself: that range is camera-proven
  (72 passes, 4K video, bursts), and a later merge with upstream then moves only the address.
- Logging: each probe writes what it saw to `ASTRO.TXT`. Card writes happen outside the shutter's task
  (HLS_EVENT), following upstream's #85 lesson that writing the log in that task delayed the next shot.
- Upstream rules kept: no OM firmware, decoded firmware or disassembly listings in the repo (they stay in
  `~/om3-work`); addresses and our own descriptions only. No push without Mason's OK.

## Section 2: finding the IS controls (phase 2)

Research only. Output: a short map in `astro/NOTES.md`, every item marked static / emulator / camera.

Questions, in priority order:

1. **Where the IS control loop runs.** om-emu's saved state has a sub-CPU store (`scpu`, `research/NOTES.md`). If the
   control loop runs on a sub-CPU or IS chip, the main firmware sends it commands and "move to X, Y, rotation" is
   a message we must learn to build. If it runs on the main processor, its target can be changed in memory. This
   decides the rest, so it comes first.
2. **How High Res Shot moves the sensor:** the function, its arguments, its units (steps per pixel), and when a
   command is accepted (between frames only, or during an exposure).
3. **Travel limits,** from the constants near that code: a prediction for P3 to check.
4. **The accelerometer read** behind the level gauge (located now, used in tracker v1).

Methods:

- Diagnostic function-name strings in the decoded main block (as the focus-stacking work found
  `fcs_check_focus_stacking_enable`): search IS-related words (`IS`, `Stab`, `HiRes`, `Shift`, `Gyro`, `Acc`, `Level`)
  and follow their references.
- The Image Stabilizer menu setting: its setting ID through the settings manager (0x60bb528f) to its readers.
- om-emu traces (`WATCH=pc,...`) while switching IS mode and entering High Res Shot: the IS hardware is not
  simulated, but the main processor's command path still runs.
- Prior work on other Olympus bodies, read only: emudojo's E-M1 II patches, cakelesscoder's E-P7 project (upstream
  rule: never change cakelesscoder's repositories).

Phase 2 delivers the four answers with evidence and a go / no-go on approach A. If the IS loop takes commands only
between frames, B or C is reconsidered here, before any probe is written.

## Section 3: probes and testing (phase 3)

Each probe is its own flash and adds one step of risk; the next starts only after the previous passes on the camera.

| Probe | What it does | Passes when |
|---|---|---|
| P0 hello | Only a log hook at the half-press site (0x60415216, upstream's camera-proven `.hook_shutter`); writes the build ID and a counter to `ASTRO.TXT` | The camera works normally and the log appears |
| P1 observe | Read only: logs the IS state found in phase 2 (mode, sensor position if readable, accelerometer) at half-press and during a long exposure | The values change sensibly (for example, position moves when the camera is shaken with IS on) |
| P2 nudge | One fixed sensor offset before a shot; a pair of shots of a stationary scene with and without it | `measure.py` finds the image offset: calibrates steps per pixel in X, Y and rotation |
| P3 drift | A constant-rate move during a 30 s exposure; then the rate is raised until the movement clips | Smear length within about 10 % of the commanded movement; travel limit measured |

Safety in every probe:

- Nothing acts without `OM3MOD/ASTRO.CFG` on the card: without it the camera behaves as stock. The file also
  holds the parameters (rates, start delay, duration), so tests change without reflashing.
- Every hook's stock bytes are checked at build time.
- The sensor moves only during an exposure, stops at its end or after a fixed maximum time (whichever is first),
  and is put back in the centre.
- Commands are capped at the travel limit expected from phase 2 (P3 measures the real one).
- Restore: the official 1.1 file in `DCOLYMP/E1479999.BIN`, hold OK at power-on (upstream's install guide).

Testing:

- **Emulator, before each flash:** the camera starts to live view, menus and half-press work, no task starts at
  power-on, every patched byte lies in a range the camera loads. Reuses upstream's `tools/emulator/session_ed1.mjs`
  and the loaded-range audit; if `tools/test/emu_test.py` / `static_check.py` cannot be pointed at a tracker-only
  build, `astro/test/` holds a small script with these four checks.
- **Host-side unit tests** (Python) for `astro/tools/measure.py` on synthetic images with known offset, rotation and
  smear.
- **Camera:** a checklist per probe in `astro/NOTES.md`. Nothing is recorded as camera-tested until Mason has run it.

## Not in this spec

Astronomy maths, the menu, latitude / azimuth entry, star-drift measurement, merging with upstream's features,
video (upstream is photo-only).
