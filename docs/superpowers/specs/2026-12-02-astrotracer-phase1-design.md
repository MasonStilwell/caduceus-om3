# In-camera star tracker for the OM-3: first spec (workspace, IS research, sensor-drift probe)

Original design approved 2026-12-02. Revised 2026-12-02 after camera-risk review. In-camera foreground blend, combined-build plan and prior-art research added
2026-12-02. Memory plan rewritten 2026-12-29 against Caduceus v0.42.1 (Section 1). Phase 2's findings and corrections from
building P0 and P1 added 2026-12-29.
Nothing camera-tested. Build and research status is in `astro/README.md` and `astro/NOTES.md`.

## Goal

An in-camera star tracker for the OM-3 (firmware 1.1), in the spirit of Pentax's Astrotracer: during a long
exposure the camera moves the sensor (IBIS) so that stars stay points. For landscapes, the camera then combines
that tracked sky with a separate long, untracked exposure of the foreground. The result is one picture with
point stars and a sharp foreground.

Target use: wide-field Milky Way / landscape astro, about 8–25 mm, exposures of about 30 s – 2 min.

## Decisions so far

| Question | Decision |
|---|---|
| Camera | OM-3 on firmware 1.1 (the body this repo supports) |
| Who does the work | Mason does most of the reverse engineering and assembly; Claude guides and pairs |
| Camera risk | Mason flashes each probe only after its prerequisites pass. P0/P1 only observe. P2/P3 require separate evidence for bounded motion and a reliable return to factory stabilization. |
| Orientation inputs | v1 uses manually entered latitude and true-north azimuth, camera pitch and roll from the accelerometer, and actual lens focal length (manual entry if unavailable). v2 measures star drift from short test frames. |
| Where it lives | Mason's fork, developed before asking upstream. Probe builds add the tracker to stock 1.1. From tracker v1 on, a combined build also adds it to a published Caduceus release, so Mason keeps the film looks for daily shooting. The tracker stays in `astro/`, changes no upstream file and uses the same address range in both builds. It can therefore be offered to Caduceus later without moving. This is one of several planned features, which will share the same build step and address-range bookkeeping. |
| Foreground | Tracker v1 takes two shots on a tripod: a long untracked exposure for the foreground and a tracked exposure for the sky. The camera merges them into one picture across a horizon the user sets. Each blend saves three files: the combined picture and both original exposures, uncombined. The OM-3's Multiple Exposure, Image Overlay and Live Composite each apply one gain or blend to the whole frame. Used alone, they would double the foreground and lay star trails over the tracked sky, so the merge needs a mask. |
| How the sensor is moved | A: drive the sensor through the stabiliser controller's own commands (main). Decoded notes for other bodies list a constant-speed drive and a rotation drive that stock firmware never sends; see Prior art. B: fake gyro rate into the stabiliser (second). C: in-camera stacking of short frames (fallback, no IS control). The factory Handheld High Res Shot already aligns stars on OM's OM-3 ASTRO and is the baseline to beat. |

## Prior art

Researched 2026-12-02. Each item gives its evidence; nothing here has been checked on Mason's OM-3.

- **Pentax / Ricoh Astrotracer** (K-1, K-3 III and others):
  - *Inputs:* latitude, compass azimuth and accelerometer tilt, plus focal length (entered by hand for lenses
    without contacts). Needs a calibration that rotates the camera more than 180° about each axis; compass ±5°.
  - *Limits:* the trackable time is the shortest time to run out of X, Y or rotation travel, capped at 5 min, Bulb
    only. Ricoh says it "does not guarantee tracking performance."
  - *Type 3 (2024 firmware):* tracks from star movement measured in a preliminary frame, with no GPS or compass. It
    fails if that frame contains ground or clouds.
  - *Type 2:* tracks at half speed as a compromise between sky and landscape. There is no in-camera sky/foreground
    blend.
  - *Patents:* US8447071, US9509920 (trackable-time limit), US9759801 and US8717441 (drift from preliminary frames).
    They apply one translation and one rotation about the centre and do not model off-centre stars.
  - *Measured:* at 16 mm, corners trailed after 3 min while the centre held.

  [Ricoh astro](https://www.ricoh-imaging.co.jp/english/explore/astro/) · [Tracking-time table](https://www.ricoh-imaging.co.jp/english/products/o-gps1/spec.html) · [Type 3](https://www.ricoh-imaging.co.jp/english/support/digital/pdf/astrotracer-type3.pdf) · [Calibration and FAQ](https://www.ricoh-imaging.co.jp/english/support/qa/o-gps/) · [US8447071](https://patents.google.com/patent/US8447071) · [US9509920](https://patents.google.com/patent/US9509920) · [Sky at Night test](https://www.skyatnightmagazine.com/reviews/cameras/pentax-astrotracer-dslr-camera-kit-review/)
- **OM's own work.** Patent US11212446B2 (Olympus, 2019, expired) tracks with sensor plus lens OIS and rotates the
  sensor for field rotation. No product shipped it. The OM-3 ASTRO (Feb 2026) instead uses Handheld High Res Shot
  on a tripod: 12 frames aligned on the stars, about 50 MP, with a starry-landscape preset. Reviewers blend the
  foreground on a computer. Whether the ordinary OM-3's Handheld High Res aligns stars as well is untested.
  [US11212446B2](https://patents.google.com/patent/US11212446B2/en) · [OM-3 ASTRO](https://explore.omsystem.com/us/en/om-3-astro) · [Manual](https://download.omsystem.com/pages/inst/om3/manual_om3astro_ENU.pdf) · [Field test](https://amateurphotographer.com/review/om-system-om-3-astro-field-test/)
- **Olympus stabiliser reverse engineering (nsud-dev notes).** Decoded from E-M5 III and OM-5 firmware.
  - *Where it runs:* a separate controller program, "LUKE", fed by the main program's `bc` module over SPI
    (`bc_sio`).
  - *Commands:* 57, including 9 centering, 10 stop, 11 drive to a target position, 12 tripod High Res, 13 start IS,
    16 handheld High Res, 31 constant-speed drive (axis, speed) and 35 rotation drive.
  - *Unsent commands:* stock firmware has no sender for 11, 31 or 35 (only the `bc com` debug command sends them).
    LUKE ignores 11 but handles 31 and 35.
  - *On the OM-3 the ids from 23 up are shifted* (read in 1.1, 2026-12-29): constant speed is **35** and rotation **39**.
    11 is ignored there too. See [the notebook](../../../astro/NOTES.md), sections 2 and 3.
  - *OM-3:* its stabiliser and sub-CPU blocks are its own builds (about 50% / 40% byte-equal to the OM-1 II), so
    command ids and handlers must be checked on 1.1.
  - *Not the stabiliser:* om-emu describes the OM-1 family's "SCPU" as a power / RTC / keys processor. It also states
    that no E143 firmware block holds the stabiliser controller's program, which may conflict with the nsud-dev
    OM-3 comparison: unresolved.

  [Stabiliser notes](https://github.com/nsud-dev/olympus-firmware-notes/blob/main/docs/hardware/stabiliser-technical.md) · [OM-3 comparison](https://github.com/nsud-dev/olympus-firmware-notes/blob/main/docs/bodies/comparison-technical.md) · [om-emu SCPU](https://github.com/flatpanda/om-emu/blob/main/docs/om1-scpu-spec.md) · [om-emu IS gap](https://github.com/flatpanda/om-emu/blob/main/docs/hle-gaps/4.4.md) · [MN103 Ghidra](https://github.com/nsud-dev/ghidra-mn103)
- **Accelerometer.** The level gauge reads a main-processor sensor. On the OM-3, om-emu expects WHO_AM_I 0x70 (an
  inferred ST LSM6DSV), with tasks ACC_MAIN and PER_SLOPE. libgphoto2 defines Olympus PTP properties for
  level-gauge roll and pitch (0xD053–0xD057, tenths of a degree). These are untested on the OM-3, but a USB host
  could use them to check the camera's own readings.
  [om-emu fidelity notes §4.6](https://github.com/flatpanda/om-emu/blob/main/emu/FIDELITY-NOTES.md) · [libgphoto2 ptp.h](https://github.com/gphoto/libgphoto2/blob/master/camlibs/ptp2/ptp.h)
- **Geometry.** For a fixed camera whose sensor only shifts and rolls, the image rotates at ω·sin δc, where δc is
  the declination of the frame centre (sin δc = sin φ sin h + cos φ cos h cos A). The centre drifts at f·ω·cos δc.
  The alt-az field-rotation formula, ω cos φ cos A / cos h, is for a mount that re-points in azimuth. It
  disagrees badly near the zenith (132″/s against 10.6″/s at 85° altitude, latitude 40°).
  - *Residual after the best shift + roll:* our own calculation, rectilinear lens, latitude 40°, pointing south at
    30° altitude, 3.36 µm pixels:

    | Lens | Exposure | Corner residual |
    |---|---|---|
    | 8 mm | 60 s | about 12 px |
    | 8 mm | 120 s | about 23 px |
    | 25 mm | 60 s | about 4 px |
    | 25 mm | 120 s | about 7.5 px |

    These are for the shift and roll that fit the **whole frame** best, checked with `astro/tools/startrack.py`. That
    fit lets the centre drift, by up to 9 px at 8 mm and 120 s. If the tracker follows the centre star instead, the
    corners are left with about 14.6 / 29.4 px at 8 mm and 4.7 / 9.5 px at 25 mm (60 / 120 s).
  - *Effect:* corners at 8 mm move up to about 2.9× faster than the centre, so tracking sharpens the centre far
    more than the corners.
- **Sky / foreground separation.** Desktop tools use a horizon line with a gradient band (Sequator), stars to seed
  a sky mask (Starry Landscape Stacker), or a machine-learned sky selection (Photoshop). Sequator's "freeze ground"
  separates moving and fixed pixels. Pixel phones segment at low resolution and upsample with a guided filter
  (under 0.5 s on a phone). Starry Landscape Stacker's advice is to grow the sky mask slightly into the foreground
  and feather it.
  [Sequator](https://sites.google.com/view/sequator/manual) · [Starry Landscape Stacker](https://www.sites.google.com/site/starrylandscapestacker/processing-images-with-starry-landscape-stacker-version-1-9) · [Pixel sky segmentation](https://arxiv.org/abs/2006.10172)

## Phases

1. **Workspace.** `research/setup.sh PATH` with Mason's own `OLY_E_147_1100_0000_0000.BIN` (toolchain, decoded
   firmware, om-emu, card image).
2. **Find the IS controls** (research only, nothing flashed).
3. **Sensor-drift probe** (the make-or-break test).
4. Tracker v1 (astronomy maths, hand-entered latitude / azimuth, menu, in-camera foreground blend, first combined
   build with a Caduceus release): **its own spec**, written after phase 3.
5. Tracker v2 (star-drift measurement, as Pentax's Type 3 does): its own spec. It must cope with foreground in the
   test frame, where Type 3 fails.

This spec covers phases 1–3.

### Success criterion for this spec

On Mason's camera, demonstrate repeatable, smooth movement at a tracking rate during a 30 s light exposure, within
a conservative range established from factory operation. Record which axes, rates, displacements and durations
passed, their measurement uncertainty, the margin retained, and the results of the recovery checks. This gives v1
a lower bound on usable motion. An unresolved safety prerequisite or insufficient motion for the proposed shot is
a valid research outcome. The physical end of travel may remain unknown.

## Section 1: build layout

Branch `feature/astrotracer`, cut from upstream `main`. All new files; no changes to upstream files.

```
astro/
  README.md          status banner (camera-tested / emulator only / analysis)
  build_astro.py     BASE -> E1479999.BIN, where BASE is stock 1.1 (probe builds) or a published Caduceus
                     release's E1479999.BIN (combined builds, from tracker v1)
                     reuses firmware/oe_container.py (parse / encode); asserts BASE's SHA-256 against a list of
                     known bases; its own HOOKS table with BASE's bytes checked at each site; refuses to build if
                     a hook site or address range is already used in BASE
  src/astro.ld       linker script: code at 0x60ab8000..0x60ac8000 (64 KiB inside section 4's GX5-proven gap).
                     build_astro.py raises section 4's loaded-end word 0x60045e94 to the 2 KiB page after the
                     last byte used, never past 0x60ac8000 and never below BASE's own value
  src/probe*.s       one source file per probe
  src/alog.s         small card log -> OM3MOD/ASTRO.TXT, using camera-proven file calls (fopen 0x608d4d22,
                     fwrite 0x608d4da9, fclose 0x608d4d2b; research/notes/areas/stock-reuse.md)
  NOTES.md           this feature's lab notebook, with upstream's status words
  tools/startrack.py star-motion maths; tools/readlog.py reads and checks ASTRO.TXT
  tools/measure.py   P2 / P3 photo analysis (offset, rotation, displacement over time, uncertainty)
  test/              the tracker's own emulator tests
```

- **One address in both builds.** The tracker lives at 0x60ab8000..0x60ac8000, in the gap after section 4
  (0x60a8f800..0x60ad8000). Upstream's GX5 probe loaded that gap to 0x60ad8000 on a real camera (2026-11-27, one
  camera session, recorded in `research/notes/2026-11-27-framing-lines-104-cross-and-ticks-in-the.md`), and
  released Caduceus builds have run code from its bottom since v0.41.
  - *Room below:* Caduceus fills the gap from the bottom (`.ext16`). v0.41 used it to 0x60a9fc80, v0.42.1 to
    0x60aa6580 (loaded to 0x60aa6800). That leaves it 70 KiB before it meets the tracker, against 27 KB of growth
    from v0.41 to v0.42. If a release reaches the range, `build_astro.py` refuses and the range is renegotiated.
  - *Cost at switch-on:* everything up to the end word is copied before the GUI's section, and that copy delays the
    first viewfinder picture. Upstream's probe s6load-1 (stock plus 982 KiB, camera) gave a black viewfinder at
    switch-on. s6load-2 (plus 590 KiB, camera) gave about half a second. Switching off inside that window can
    start upstream's #124 boot loop. So the end word covers only what is used. With 16 KiB of code, a probe build
    copies 178 KiB more than stock, and a combined build 86 KiB more than v0.42.1. Keep both small, and time
    switch-on to the first picture against stock in P0.
  - *Rejected, 0x6102f000..0x6103f000 (the 2026-12-02 plan):* since v0.41-beta5 Caduceus uses that RAM as scratch
    space that is not loaded (Halation Radius's work area, diagram row tables, live-tone data, and the SD card
    build's records at 0x6103ef00). A combined build would overwrite the tracker during a Halation photo. Loading
    section 6 to 0x6103f000 is also exactly what s6load-1 did.
  - *Rejected, 0x60f49800 (the first plan):* it is Caduceus's `.ext11`.
- **Firmware build only.** Combined builds start from the release's firmware build. The SD card build loads its code
  after start-up and checks its own memory windows, so it needs separate work.
- **Shared hook sites.** In a combined build, a site Caduceus already hooks is chained rather than overwritten.
  `build_astro.py` reads what BASE has at the site, points the site at the tracker's handler, and then goes on to
  Caduceus's handler with every register as it was. The tracker's handler comes first, because Caduceus's does not
  return to it: it ends the event itself. The half-press call at 0x60415216 is such a site: P0 uses it, and
  Caduceus hooks it for its own handler (`pr_hook`). A combined build also passes Caduceus's own
  `tools/test/emu_test.py` before going on the camera.
- **Start-up order.** The start-up copies the sections one after another while section 1's code already runs, and the
  tracker's code is in section 4. A hook in sections 1 to 3 therefore goes through a gate in section 1's tail, which runs only
  the camera's own call until section 4 is marked ready. The builder refuses a build without room for its gates. The emulator
  loads everything at once and cannot show this fault by itself; `astro/test/test_probe1.py` makes it show.
- **Combined builds follow Caduceus releases, not `main`.** Each build's ID names both parts (for example
  "v0.41 + astro-v1"). Merge upstream into the fork; never rebase or rewrite history.
- Logging: collect timestamped observations in a bounded memory buffer. A separate task writes `ASTRO.TXT`
  when the camera is idle. A slow, full, locked or removed card must never delay capture, stopping motion or
  returning control to the camera. Mark a run with missing evidence inconclusive. Upstream's debug log
  (`firmware/src/debuglog.s`, #85) is the model. The main program runs on several CPUs with separate caches, so each CPU
  has its own event list, in uncached memory.
- Upstream rules kept: no OM firmware, decoded firmware or disassembly listings in the repo (they stay in
  `~/om3-work`); addresses and our own descriptions only. No push without Mason's OK.

## Section 2: finding the IS controls (phase 2)

Research only. Output: a short map in `astro/NOTES.md`, every item marked static / emulator / camera. **Read in the
firmware 2026-12-29; its section 1 has the short answers.** What needs the camera is still open.

Questions, in priority order:

1. **Where the IS control loop runs.** Prior art places it on a separate stabiliser controller, reached from the
   main program's `bc` module over SPI. The `scpu` store in om-emu's saved state is most likely the power / keys
   processor, not the stabiliser. On 1.1, find the `bc` module and its command sender, and establish whether the
   update file contains the controller's own program. Check whether the commands for centering, stop, target
   position, constant-speed drive and rotation drive exist with the ids decoded for the E-M5 III / OM-5, and which
   ones the OM-3's controller handles. Finding a command that moves the sensor still leaves the question of where
   the factory checks take effect.
2. **How High Res Shot moves the sensor.** Tripod and handheld High Res use their own `bc` commands on the other
   bodies. Trace the factory command, coordinate origin, units, axis signs, and
   acknowledgement or position feedback. Distinguish a requested target from a measured position. Establish when
   commands are accepted and who owns the actuator during a light exposure.
3. **Which motion the controller protects.** Identify the factory checks for position (including simultaneous
   X, Y and rotation), rate and duration. Establish what the controller does if updates cease while a command is
   active, how it releases or parks the sensor, and how to observe that handoff. Record uncertainties about
   sustained or repeated motion. A constant near the control loop alone cannot justify a powered test.
4. **Which events delimit the light exposure.** Identify candidate start, end and abort signals for P1 to verify.
   The known half-press hook reports button activity. A Live Time half-press can refresh the preview during an
   exposure, and long-exposure noise reduction can take a second, dark frame after it.
   [Shutter hook notes](../../DEVELOPER_NOTES.md) · [OM-3 Bulb/Time](https://learning.omsystem.com/OM-3/zz_html_manual/en/taking_pictures_using_b_24.html) · [OM-3 noise reduction](https://learning.omsystem.com/OM-3/zz_html_manual/en/noise_reduction_98.html)
5. **The accelerometer read** behind the level gauge, including its axes and reference orientation for tracker v1.
   Leads: tasks ACC_MAIN and PER_SLOPE, sensor WHO_AM_I 0x70. Compare with the PTP level-gauge properties if a USB
   host can read them.
6. **How the camera combines frames, for the foreground blend.** The OM-3 already merges frames in three places:
   - Multiple Exposure: two shots, or a saved RAW as the base with Overlay.
   - Image Overlay in playback: up to three RAWs, gain 0.1–2.0 each.
   - Live Composite: lighten blending.

   Find where each one combines pixels (main processor or image processor) and whether it works on RAW or
   developed data. Establish whether a per-pixel weight or mask could replace the whole-frame gain. Find how Live
   GND draws and applies its adjustable boundary (position, angle, soft / medium / hard edge), the factory precedent
   for a horizon control. Record whether two full-resolution frames fit in memory together and whether the result
   can be written as RAW. This question involves image data only and no sensor motion.
   [Multiple exposure](https://learning.omsystem.com/OM-3/zz_html_manual/en/multiple_exposures_145.html) · [Image overlay](https://learning.omsystem.com/OM-3/zz_html_manual/en/image_overlay_189.html) · [Live Composite](https://learning.omsystem.com/OM-3/zz_html_manual/en/taking_pictures_using_b_livecompo_25.html) · [Live GND](https://learning.omsystem.com/OM-3/zz_html_manual/en/live_gnd_shooting_142.html)

Methods:

- Diagnostic function-name strings in the decoded main block (as the focus-stacking work found
  `fcs_check_focus_stacking_enable`): search IS-related words (`IS`, `Stab`, `HiRes`, `Shift`, `Gyro`, `Acc`, `Level`)
  and follow their references.
- The Image Stabilizer menu setting: its setting ID through the settings manager (0x60bb528f) to its readers.
- om-emu traces (`WATCH=pc,...`) while switching IS mode and entering High Res Shot: the IS hardware is not
  simulated, but the main processor's command path still runs.
- Prior work on other Olympus bodies, read only: nsud-dev's stabiliser notes (the command map above), om-emu's
  hardware notes, emudojo's E-M1 II patches, cakelesscoder's E-P7 project. The E-P7 notes cover IS only as High Res
  Shot missing on that body and warn that "a wrong IS command is a hardware-side risk." Upstream rule: never change
  cakelesscoder's repositories.

Phase 2 records the evidence for approach A and any questions P1 can resolve by observation. If the factory
path accepts only between-frame commands or its protections cannot be established, hold powered work on A.
Approach B (synthetic gyro rate) needs its own evidence for bounds, expiry of a stale rate and handoff before
it can enter P2. Approach C (short-frame stacking) remains available if neither motion path qualifies.

## Section 3: probes and testing (phase 3)

Each probe has its own build. Record each prerequisite and pass result in `astro/NOTES.md`, with build hash,
configuration, body/lens settings, timestamps, RAW filenames and evidence status (analysis, emulator or camera).
Only Mason's observations on the OM-3 count as a camera pass.

### Before the first flash and before each probe

- **Stock night baseline (no firmware change).** On a clear night, shoot the same sky and foreground from a tripod
  in three ways: an untracked single frame at each planned focal length and duration, the factory Handheld High
  Res Shot, and a short frame showing the lens's star shape. These set what the tracker has to beat. They also show
  whether the ordinary OM-3's Handheld High Res aligns stars as the OM-3 ASTRO does.
- **Stock reference.** Before P0, save reference RAW frames of a fixed detailed target on a tripod, with focus,
  zoom and framing fixed. Record centering repeatability, an ordinary stabilized shooting sequence, back-to-back
  captures and the results after a power cycle. Use the same setup and stock variation for the recovery checks.
- **Flash and restore.** Confirm the OM-3 is on 1.1, fully charge the battery, back up the test card and prepare
  a separate, labeled stock restore card. Both images use `DCOLYMP/E1479999.BIN`. Read back and hash the file
  on each card against its own expected SHA-256. Follow the [install and restore procedure](../../INSTALL.md),
  including the update-complete light before removing power or the card. Stock restore depends on a working
  updater and covers firmware faults only. A persistent IS fault after restore calls for service.
- **Build and emulator.** Verify the stock and decoded hashes, original hook bytes, allowed changed ranges,
  loader bounds and final encoded package. Before each flash, boot that build to live view, operate menus and
  half-press, check no probe task starts at power-on, and run the loaded-range audit. Reuse
  `tools/emulator/session_ed1.mjs` and the upstream test scripts where possible, otherwise use `astro/test/`.
  The emulator cannot establish still-capture timing or actuator behavior. [Emulator coverage](../../../research/TESTING.md)

### P0 and P1 — observation only

Build both without any probe motion-command path. Without a valid `OM3MOD/ASTRO.CFG`, probe logging stays off.
P0 passes when a half-press at the existing hook produces the correct build ID and counter, and ordinary shooting
passes with logging both on and off.

P1 records button events, light-exposure start/end, dark-frame activity, IS mode and available position, fault and
accelerometer observations against one clock. On the camera, compare a timed single still with a half-press and
release without a shot, and repeat the still with long-exposure noise reduction enabled. Verify that only the light
frame qualifies and that only one start/end pair is issued per shot. Observe an early-ended Bulb/Time exposure and
a Live Time preview refresh as negative cases for the initial timed-still mode. Verify ordinary factory IS returns
to its idle state after shooting. Record whether each position reading is actual feedback or a command echo.
If phase 2 locates the factory frame-combining path (question 6), also log its entry, buffers and output format
during an ordinary Multiple Exposure shot and an Image Overlay.

### Before P2 goes on the camera

All four items must pass for the proposed P2 build and configuration.

1. **Prior camera results and mode.** P0 and P1 passed on this body. Record the verified light-exposure events.
   The initial setup uses a tripod, a single timed still in M, one specified shutter type, body IS under the verified
   factory controller, and a lens without optical stabilization. Missing state, other drive modes, High Res Shot,
   Bulb/Time, lens stabilization and video leave the probe disarmed.
2. **Numerical bounds.** Record the smallest useful single-axis nudge and the factory evidence for its units,
   magnitude, rate, dwell and repetition limit. Quantify the margin inside factory-protected motion, allowing for
   uncertainty in the starting position and stopping distance. Preserve factory protection in the selected mode.
   Enforce those bounds in the build, including the full path back to center.
   Configuration may select a smaller test.
3. **Independent stop and handoff.** Identify the controller-side expiry or independent stop that still works if
   the sender stalls or misses exposure end. Cite the factory behavior supporting it and specify its maximum stop
   time. Normal completion, early end, fault or deadline must end probe commands, return ownership to factory IS
   and disarm. If a stale target can remain active, keep P2 off the camera. **Open, 2026-12-29:** no such expiry was
   found in the controller's program. A High Res offset (command 12) is held until the next command. P1 records
   whether the camera's own end-of-exposure commands release it.
4. **Arming and failure tests.** Require a valid, build-matched `OM3MOD/ASTRO.CFG` and a fresh, deliberate operator action
   for one shot. Consume the arm on the first attempt. A lingering config file, ordinary half-press, reboot or
   immediate second shot cannot re-arm it. Exercise the actual probe logic on the host or emulator with missing,
   malformed and overflowing values, out-of-bounds paths, missed/duplicate events, sender stall, low battery and
   failed card I/O. Verify rejection, bounded shutdown and stock handoff as applicable. Record how on-camera
   evidence will confirm the physical handoff.

### P2 — calibrate small offsets and verify recovery

Start at center. **After confirmed light-exposure start**, apply one small fixed offset on one axis. For a clean
measurement, illuminate the fixed target briefly after the offset settles. Take matching center reference frames
with the same illumination. Release the offset at the earliest of the preset dwell deadline, exposure end or
abort, and let factory IS recenter. Repeat positive and negative offsets separately for X, Y and any supported
rotation, returning to center between shots.

P2 passes per axis when repeated RAW measurements establish sign, scale (pixels or angle per command unit),
cross-axis motion and centering within the stock reference variation. Check center and corners for rotation.
Within the same small nudge and dwell bounds, let the independent stop expire while the shutter remains open and
the sender issues no further command. Verify the release time and recentering from measured position or timed
optical evidence. A later centered image alone cannot establish when the release occurred. Record unsupported
axes explicitly and run the recovery checks below.

### Before P3 goes on the camera

- P2 passed on this body for **every axis used in the proposed run**, including release at the deadline,
  optical recentering, normal stabilized shooting and the post-power-cycle checks.
- Write down a finite set of trajectories in physical or calibrated image units. For each, record the expected
  displacement, rate, duration, repetitions and safety margin. Cover only combinations with evidenced factory
  protection and a bounded return to center. A brief P2 nudge alone cannot justify a 30 s active interval.
- Test the P3 build's full trajectories, accumulated motion, axis combinations, timing and failure paths against
  those bounds on the host or emulator. Reapply the P2 arming, independent-stop and flash checks to this build.
  Set a maximum allowed deviation in pixels from smooth motion at the selected tracking rate and a sampling
  interval and measurement precision capable of detecting it. Verify `measure.py` on synthetic smooth and
  stepwise tracks with identical endpoints, as well as known offsets and rotations.

### P3 — demonstrate a usable range

Run the shortest planned trajectory first. Start only after confirmed light-exposure start and release control
at the first of light-exposure end, the fixed run deadline or an abort. Progress only through the predeclared,
bounded cases that pass, ending with a 30 s light exposure at a rate relevant to an 8–25 mm lens. Measure position
**during** the exposure using a fixed target illuminated at known times, or independently verified position feedback
tied to optical measurements. Use monotonic timestamps to compare the measured path with the commanded one.

For each passing case, require the correct direction, net displacement within about 10% of the command, and
individual time samples within the predeclared smoothness tolerance. Repeat to measure variability. Report the
tested positions, rate, duration and combinations that pass with margin. Do not increase travel or rate to find
a clipping point or a mechanical stop. A plateau in an image could indicate a software limit, a lagging actuator
or contact with a stop. Repeated drive against a stop could stress or heat the assembly. End the series on the
first unexpected plateau, jump, IS error, abnormal vibration, missed deadline, missing evidence or failed recentering.
Disarm and investigate before any further motion.

**Post-run checks for P2 and P3.** After each motion case, confirm the controller released the command, check for
IS errors and take an unarmed center reference. Before advancing to the next probe or declaring P3 complete,
compare ordinary stabilized shots, an immediate second shot and post-power-cycle framing with the stock baseline.
Record any unexplained change as a failed recovery check.

## Requirements carried into tracker v1

Phase 3 supplies actuator measurements. Tracker v1 has its own design and sky acceptance tests.

| Requirement | What the v1 spec must decide or demonstrate |
|---|---|
| Pointing and lens inputs | Define latitude sign, azimuth from true north, pitch and roll relative to the sensor, calibration and acceptable input error. Use actual focal length in mm and offer manual entry for lenses that do not report it. Define what changing zoom or orientation does to an armed shot. |
| Motion and available exposure | Use fixed-camera geometry: roll at ω·sin δc, not the alt-az field-rotation formula (see Prior art). Check the maths against an independent projection model (e.g. astropy / astroplan) across pointing directions, including near the zenith and the pole. Compute the X/Y/rotation trajectory in calibrated sensor coordinates. Use only supported axes and calculate maximum exposure from pointing, focal length, starting position, the whole path and the measured margins. Show the permitted duration and decline shots outside it. |
| Capture modes and lifecycle | Specify arming, cancel, status and recovery in the menu. Identify supported shutters and body/lens stabilization combinations. Ordinary M ends at 60 s, so validate Bulb or Time separately before claiming 120 s. Cover early release, timer expiry, Live Time refresh, post-shot dark frame and the next shot. [OM-3 manual exposure](https://learning.omsystem.com/OM-3/zz_html_manual/en/taking_pictures_using_m_23.html) · [OM-3 lens IS behavior](https://learning.omsystem.com/OM-3/zz_html_manual/en/image_stabilizer_118.html) |
| Photographic acceptance | Set a numerical limit in pixels for residual star trailing at the center and corners. Compare tracked and untracked RAW frames of the same sky, with a short reference for the lens's star shape. Test the claimed focal lengths, sky directions, camera rolls and exposure durations, including 120 s if supported. Record where wide-field projection or lens distortion limits corner performance. Rigid shift + roll leaves a geometric corner residual (about 23 px at 8 mm and 7.5 px at 25 mm after 120 s; see Prior art), so the permitted duration must also respect the corner limit, not only the sensor's travel. Compare with the stock night baseline, including Handheld High Res. |
| Foreground blend | Specify the shot order (foreground or sky first), how the second shot is armed and the two frames paired, and what invalidates a pair: camera moved, settings or zoom changed, power off, too long between shots. Give the foreground frame its own shutter, aperture and ISO, including Bulb/Time beyond M's 60 s (timer up to 30 min) and its long-exposure noise-reduction dark frame. The tracked frame must start from the position the foreground frame used, so the two frames align at the start. Let the user set the horizon in live view (position, angle, edge softness, like Live GND), or justify an automatic mask. The foreground smears across the tracked frame by the full tracking displacement, so the transition band must be at least that wide near the horizon. Specify the merge (per-pixel weights on RAW or developed data). Output: every blend writes the combined picture plus both original exposures as unmodified RAW files. Define the combined picture's format, a naming or metadata link between the three files, and what happens if the card fills or the merge fails part way (the originals are still kept). Acceptance: no doubled foreground and no star-trail ghosts outside the transition band. Document where a straight line fails, such as trees or peaks crossing it. If a masked in-camera merge proves infeasible, fall back to saving a matched pair for blending on a computer. A whole-frame Multiple Exposure / Image Overlay result does not count as the blend. [Bulb/Time timer](https://learning.omsystem.com/OM-3/zz_html_manual/en/bulb_time_comp_settings_150.html) |
| Landscape use | When the blend is not used, explain in the shooting UI or guide that tracking the sky blurs a stationary foreground. State which sky and landscape results the demonstrated exposure range can deliver. |

For scale, a frame-center star near the celestial equator moves about 0.22 mm on the focal plane of a 25 mm lens
in 120 s (about 65 OM-3 pixels). A 10% rate error leaves about 6.5 pixels of trailing there. This calculation
explains why P3's displacement check alone cannot set v1's image-quality threshold.
[Sidereal rate](https://aa.usno.navy.mil/data/siderealtime) · [OM-3 sensor size](https://learning.omsystem.com/OM-3/zz_html_manual/en/specifications_309.html) · [OM-3 image dimensions](https://learning.omsystem.com/OM-3/zz_html_manual/en/image_quality_detailed_settings_126.html)

Tracker v1 implementation, v2 star-drift measurement, merging with upstream's features and video remain outside
phases 1–3.
