# Star tracker: lab notebook

OM-3, firmware 1.1 only. Nothing here has been on a camera. Each item says how it is known:

- **static**: read in the decoded firmware. What the code does, not what the hardware then does.
- **guess**: a conclusion from static reading that nothing checked.
- **notes**: from other people's notes, on the body they name.
- **emulator**: seen in om-emu. It does not simulate the stabiliser, still-capture timing or the image DSP.
- **camera**: seen on Mason's OM-3. None yet.

Main-program addresses are run addresses (0x60021020 + file offset). No firmware, listings or graphics belong in this
repository: addresses and our own descriptions only.

## 1. Short answers to the spec's questions

| Question (spec, Section 2) | Answer so far | Known |
|---|---|---|
| 1. Where does the IS control loop run? | On a separate two-core controller ("LUKE"). Its program is component 3 of the update file. The main program's `bc` module sends it commands. | static |
| 2. How does High Res Shot move the sensor? | Command 12: an absolute X/Y offset from the base position, in 1/3000 mm, reached by a 15 ms glide and then held. Sent between exposures. | static |
| 3. What does the controller protect? | Little that we found. Command 12 has no range check. Speed and rotation drives stop at fixed limits. **No expiry of a held target was found.** | static |
| 4. Which events delimit the light exposure? | See section 4. | static |
| 5. The accelerometer | Roll and pitch in 0.1 degree steps, refreshed every 30 ms. | static; emulator for the values |
| 6. How are frames combined? | All in raw. Live GND's last step merges two raw frames across a straight line. | static; the merge rule is a guess |

What this means for the plan:

- **Approach A is possible on paper** for X and Y, with command 12 sent about 20 to 30 times a second during the
  exposure. Stars at 25 mm move about 1.8 um/s, so each step would be far below a pixel.
- **P2 is blocked by the spec's own rule.** "Before P2", item 3, says to keep P2 off the camera if a stale target can
  stay active. We found nothing in the controller that ends a held target by itself. Either the camera's own
  end-of-exposure sequence proves to be that independent stop (P1 can show it), or the rule needs a decision by Mason.
- **Rotation is harder than X/Y.** Each rotation command drops the High Res offset (section 3).
- **The constant-speed drive is no use here**: its smallest step is about 1 pixel per second.

## 2. Stabiliser: the main program's side (`bc`, "Blurring Correction", about 0x60155000..0x60178000)

All static.

- **Command table** 0x6023e9dc, 16 bytes per id: +0 byte sent to the controller, +2 reply type, +4 encoder, +12 decoder.
  Names come from the debug command `bc` (parser 0x6016270e, printer 0x60164143).

  | id | byte | command | arguments |
  |---|---|---|---|
  | 6, 7 | 10, 11 | shake detection start, stop | |
  | 8 | 12 | mode | drive mode, detection mode |
  | 9 | 20 | centering | |
  | 10 | 21 | stop | |
  | 11 | 22 | target position | x, y, roll |
  | 12 | 23 | High Res drive | x, y (signed 16 bit) |
  | 13, 14, 15 | 24, 25, 26 | start IS, end IS, switch IS | |
  | 16 | 27 | handheld High Res | 2 bytes |
  | 17 to 25 | 30 to 38 | status reads (18 exposure-centre sync, 20 exposure end, 24 long-exposure framing assist) | |
  | 26 to 31 | 40 to 45 | parameters | |
  | 32 | 70 | step | axis mask, step |
  | 33, 34 | 71, 72 | sine drives | |
  | 35 | 73 | constant speed | axis mask, speed |
  | 36, 37 | 74, 75 | time series, special | |
  | 39 | 77 | rotation | amount |
  | 41 to 44 | 80 to 83 | set and get parameters | |
  | 45, 46 | 84, 85 | controller memory write, read | |
  | 55 to 63 | f0 to f9 | controller firmware update and others: **never send** | |

  **The ids from 23 up differ from the E-M5 III / OM-5 notes.** Their 31 (constant speed) and 35 (rotation) are 35 and
  39 here. The bytes on the wire are the same.
- **Send and wait** 0x6016dae2 `call ..,[d2,a2],12`: a0 = a 104-byte packet (u16 id at +12, arguments from +16, the
  controller's status byte comes back at +14), d0 = a number for the log. Returns a u16 error. **Send only** 0x6016d94e
  `[d2,d3,a2,a3],20`: callback at packet +0. Unknown ids return 33318.
- **What stock sends.** None of the 49 waiting senders uses 11, 33, 35 or 39. Most of the 42 non-waiting senders' ids are
  not resolved.
- **A layer above, `bc_stage`** 0x6017580a: a0 points at a u16 operation (table 0x6023f470): 5 High Res move, 7 stop,
  8 centre, 9 step, 11 read positions.
- **High Res Shot's offsets**: table 0x6023f3e0, 8 rows. In tenths of a pixel, x and y: (0,0) (15,5) (20,-10) (5,-15)
  (-10,-10) (-10,-20) (5,-25) (15,-25). Four whole-pixel phases and four half-pixel phases. Reader 0x6017608c.
  Sent between exposures, never during one.
- **Status of a High Res move**: bit 3 = did not settle (stock tries up to 3 times, then error 33383), bit 7 = error 33345.
- **A failed command inside the camera's own sequence switches the IS module off** (0x6016cc2b sets an error flag and
  code). Whether that lasts until power-off is a guess. So a tracker must send its commands itself, not through that
  sequence, and read the status itself.
- **Capture sequence**: it asks this module through 0x6016a1f7 (a0 -> u16 request id): 7, 8 and 9 at
  0x603de426 / 0x603de452 / 0x603de485, and 10, "exposure start" with its parameters, at 0x603de649.

## 3. Stabiliser: the controller's program ("LUKE")

Component 3 of the update file, 262,080 bytes, the same processor family, two cores. Core 0: address = file offset +
0x40002400. Core 1: file offset + 0x3ffdc827 (all 11 string references agree). All static. The arithmetic goes through
extension instructions whose meaning (multiply, divide) we inferred.

- **Command 11, target position, is ignored**: byte 0x22 goes to the default handler. The E-M5 III does the same (notes).
- **Units.** Position is in 1/3000 mm (0.1 pixel). Two things agree: High Res Shot's table (10 units = 1 pixel of 3.33 um)
  and the controller's own constant 3000. The loop runs 8,000 times a second.
- **Command 12, High Res drive** (core 1, 0x40003671): glides for 120 ticks (15 ms) along a raised cosine from where the
  sensor is to base + offset, then holds. The offset is absolute, so errors do not add up. **No range check**: a plain
  16-bit sum. The controller reports the move as settled after 30 to 50 ms, which allows about 20 to 30 moves a second.
- **Command 39, rotation** (0x4000525a): relative to the measured roll, in 1/16384 degree (range about 2 degrees), a
  40 ms glide. It moves the base, so steps add up. **It drops the High Res offset**: the new target is base + rotation
  only, so x and y must be sent again after each rotation step. For 50 to 100 ms the picture is in the wrong place.
- **Command 32, step** (0x40000502): relative to the *measured* position, at once, without a glide. Noise adds up.
- **Command 35, constant speed** (0x40003489): one speed for all chosen axes. The smallest is 10 units/s = 3.33 um/s,
  about 1 pixel per second. Too coarse, and x and y cannot differ. It runs until the sensor is 1.50, 1.00 or 0.10 mm
  from base (by mode). No timer.
- **Nothing found that ends a held target.** The timers we read only decide when a move counts as settled. This is
  "not found in the paths read", not "proved absent". The known ways back are stop (10) and centering (9), and both
  need the main program to be alive.

Needs the camera: axis signs, how well a held offset holds during an exposure, what happens with IS on and off, and what
the camera's own end-of-exposure commands do to an offset.

## 4. Which events delimit the light exposure

All static unless marked. The camera has three layers that know: the shutter driver, the step engine that runs a capture,
and the task TAKE_MAIN. P1 listens to all three, so that a camera run can show which one is right.

- **Best start: 0x60134176**, a command goes to the shutter driver. d1 = the command, byte +2 of the record a2 = the type.
  Light starts with command 18 or 24 (timed), 19 (Bulb, or the Live timer) or 22 (Live opens the curtain), type 0.
  20 = stop, 23 = Live closes the curtain. The curtain moves shortly after, by a time nobody has measured.
- **Best end: 0x60180516**, the driver reports. Bit 0x20000 of d0 = the time is up and the second curtain is released:
  the end of the light. Bit 0x40000 = the curtain has finished. 0x100000 and 0x10000 come about 50 and 10 ms before the
  end.
- **The dark frame is a second request with type 1**, as long as the light frame, curtains shut. Both places above show
  the type, so it is easy to leave out. Bulb, Time and Live Composite always take one unless noise reduction is Off.
- **The silent shutter never reaches the shutter driver.** For it: the step engine, 0x6089b152, d1 = the step.
  0x10100000 is the first exposed frame, 0x11000000 the last, but only when bit 2 of the capture's flags (+140) is set:
  step numbers mean something else in other modes. Rows are read one after another, so the end differs per row.
- **TAKE_MAIN** says "exposure over" at 0x603ddf1e (stills, Bulb) and 0x603df07b (Live Time). Its start message is sent
  before the shutter opens, so it is no true start. In om-emu, 0x603ddf1e comes at each full press (emulator).
- **A Live Time preview refresh sends no shutter command and no end event.** So the first place above does not take it for
  a new exposure.
- **Abort.** With the mechanical shutter the rest of the time becomes 100 ms and then the normal end events follow. An
  abort before a frame starts still runs that frame for 200 ms. What happens at power-off, card door or low battery was
  not found, so **a tracker needs its own time limit** besides these events.
- **Context.** The first three places run in interrupts, or something close to it (a guess for two of them): no waiting there.
- 1 to 60 s stills seem to use an electronic first curtain (command 24, not 18): static, and the OM-1 notes say otherwise.

Useful variables: 0x62a67cf0 TAKE_MAIN's state (14 still, 16 Live, 17 Live Composite, 9 abort); 0x62b27d30 the active
capture, 0 = none; 0x62a74a90 1 = a dark frame follows; 0x62a75094 1 stop, 2 abort or error; 0x62a74b6c the shot's first
error. **There is no single "light is on the sensor" variable that we found**: a tracker keeps its own.

Not traced: Live Composite's own events.

## 5. How the camera combines frames

All static. Names come from the firmware's own trace tables. The arithmetic of the image DSP's jobs is in microcode that
we cannot decode, so what a job does to the pixels is a guess from its name and inputs. Every path below works on raw
frames (5208 x 3912, stride 5360), before development.

| Feature | Routine | Inputs | Boundary or mask? |
|---|---|---|---|
| **Live GND, last step** (DSP job 18) | 0x608a16f8 -> 0x608a2a3f -> wrapper 0x604513ec | two raw frames, output, line | **a straight line** (width, A, B, C). No gain |
| Live GND, gradient (job 19) | 0x608a133c | up to 32 raw frames | the same line, with a gain |
| Live ND (job 9) | 0x608a7c25 -> 0x604511e6 | a list of raw frames with black levels | none |
| Live Composite (job 2) | 0x603e964c -> 0x604b23c9 | two raw frames | none seen |
| Multiple Exposure, Image Overlay | 0x6055b34e -> 0x604b1fa2 | two raw frames, one gain each | none |

- **Job 18 is the best candidate for the foreground blend.** Live GND uses it to join a strongly and a weakly
  noise-reduced copy of one picture. Its two inputs are plain raw addresses (setters 0x608a497c and 0x608a4b33), so two
  different exposures could take their place. That it fades from one to the other across the line is a strong guess.
- **The line** (computed at 0x608a03f1, kept at 0xa34fb79c): A = -sin(rotation) x 16384, B = cos(rotation) x 16384, C in
  half pixels. C also holds a shift that depends on the ND step: leave it out for a plain blend. The three edge
  softnesses are 5, 10 and 20 % of the picture's width (table 0xa34fb814). Settings come from 0x60063380: 0xa961
  softness, 0xa999 x and y, 0xa982 rotation, 0xa951 ND step (meanings are a strong guess).
- **0x608a16f8 frees both inputs afterwards.** Calling 0x608a2a3f with our own parameter block avoids that, but then our
  code must wait for the DSP's event itself.
- **Not known:** the shape of the fade and whether its ends are exactly 0 and 1; which input lands on which side;
  whether the first frame's buffer can be kept through a second long exposure (two inputs and one output are about
  101 MB); how to hand the result to development and saving.
- **A straight horizon only.** Trees or peaks that cross the line would need another way (job 6 is a candidate on the
  E-M5 III, notes; not read here).
- **Next probe for this question** (camera, moves nothing): fill two raw buffers with different constants, call job 18
  with a known line and save the output. That one run gives the fade, the ends and the sides.

## 6. Tilt

- **Reader** 0x6007d59f fills a record: +2 roll and +6 pitch in 0.1 degrees (signed 16 bit), +4 and +8 say whether each
  is valid, +10 orientation. Upstream found it (`research/notes/`); static.
- Task ACC_MAIN refreshes it every 30 ms (static).
- What pitch means physically (its zero, its sign, how it acts near the zenith) needs the camera.

## 7. The camera's main program: what our code has to respect

- **The start-up loads the firmware in pieces, while the first piece already runs** (static; upstream's section order audit,
  2026-11-17, and its boot loops of v0.20 test 1). CPU 2 copies section 1, 2, 3, 4 and so on. After section 1 CPU 0 already
  starts the stabiliser's task, whose first command passes 0x6016da32 and 0x6016da6c. Nothing there waits for section 4,
  where our code is. **So a hook in sections 1 to 3 may not jump to our code directly.** `build_astro.py` puts a gate
  for each of them in section 1's tail (0x6031ef44): until bit 3 of the ready word 0xa32de58c is set, it runs the camera's own call
  only. The shutter button's hook needs none: only section 6 calls it, after a wait for sections 6 and 7. The first P1 build had no gates,
  and no emulator run showed it, because om-emu has every section in place from the start. A review found it before any
  flash.
- **Several CPUs** (0x8050 holds this CPU's number, 0 to 3; static). Their caches do not follow each other (camera, upstream's
  notes: a second CPU reads flags through the uncached address). So the probes read and write everything that changes at
  its address + 0x40000000, and each CPU has its own event list. No CPU waits for another.
- **LOCK 0x60075f73 / UNLOCK 0x60075fbc** masks interrupts, and also stops task switches when it runs in a task. It
  tests for that itself, so it is right in interrupts too (static). It does not stop the other CPUs.
- **The shutter button** (0x60415216): the event word is 0x02000100 half-press, 0x02010100 its release, 0x02000101 full
  press, 0x02010101 its release (emulator). A full press comes between a half-press and its release. The table at
  0x60624d1c has two more press and release pairs in byte 2: 4 and 5, 7 and 8 (static; what presses them is not known, perhaps
  a remote or the app). The camera's handler turns 7 and 8 into 0 and 1, but only after our hook.

Stock routines the probes call. Registers and frame are those of the camera's own calls. Upstream uses all of them on the
camera, except where it says otherwise.

| Routine | Call | In, out |
|---|---|---|
| fopen 0x608d4d22 | `[],4` | a0 path, a1 mode -> a0 file or 0. "w" does not truncate |
| fread 0x608d4eb7, fwrite 0x608d4da9 | `[d2,d3,a2,a3],24` | a0 buffer, d0 size, d1 count, a1 file -> d0 count |
| fclose 0x608d4d2b | `[d2,a2,a3],16` | a0 file |
| malloc 0x60024068 | `[],4` | d0 bytes, at most 16448 -> a0 uncached memory or 0 |
| LOCK, UNLOCK | `[d2],8` | d0 0 -> d0 token; d0 token |
| sdl_heap_alloc 0x60dd92e0 | `[],4` | d0 bytes, a0 tag 0x60de941d, d1 260 -> a0 (the task's stack) |
| sdl_task_create 0x6004da3f | `[d2,d3,a2,a3],56` | a0 name, a1 entry, d0 d1 0, (4,sp) priority, (8,sp) stack size, (12,sp) stack -> d0 id |
| sdl_task_start 0x60030899 | `[d2,d3,a2],16` | d0 id -> d0 0 or more: started |
| sdl_dly_tsk 0x60031581 | `[d2,a2,a3],16` | d0 about ms |
| level gauge 0x6007d59f | `[d2,d3,a2,a3],20` | a0 a 12-byte record (section 6). Upstream calls it from the GUI only |

All of them may change d0, d1, a0, a1 and MDR, like any call here.

## 8. P0: is our code there? (emulator only)

`src/probe0.s` + `src/alog.s`. One hook: the shutter button. It counts half-presses and, when the card has
`OM3MOD/ASTRO.CFG` with the build's id and `log=on`, writes `OM3MOD/ASTRO.TXT` a second after the last event with the
button up.

- **Emulator, stock 1.1 and Caduceus v0.42.1:** live view, menu, half-press and full press work. The log has the right
  build id and count. Nothing of ours runs before the first shutter event, and no task without a valid ASTRO.CFG. A wrong,
  damaged or empty ASTRO.CFG leaves the log off. A full list counts what it lost.
- **Emulator, stock 1.1:** om-emu's audit finds no changed byte that the start-up does not load.
- **For the camera:** time switch-on to the first picture against stock (the build loads 164 KiB more). Shoot with and
  without ASTRO.CFG. The first half-press after switch-on looks for ASTRO.CFG on the card in the camera's own shutter task: see that
  it is not slower. Try it with no card and a locked card too.

## 9. P1: what happens when? (emulator only)

`src/probe1.s`. Ten hooks that only listen: the button, the shutter driver (2), the step engine, the stabiliser's commands
and answers (2), TAKE_MAIN's "exposure over" (2), and the two frame-combining calls of section 5. **No path to a motion
command**: a test checks every call that leaves our code against a list. The tilt is logged at each half-press and at the
end of an exposure.

- **Emulator:** with section 4 marked "not ready" and junk where our code goes, each of the seven gated places runs the camera's
  own call with the same registers and stack as stock. That shows the gates work, not the real loading times.
- **Emulator:** at every place the camera's own routine gets the same registers and stack as on stock. Each kind of event
  is logged as given. No file is written while an exposure is open.
- **om-emu reaches only the button, "exposure over" and the stabiliser places by itself**, because it takes no real
  still. All the others were entered with made-up values. So the emulator shows that P1 is transparent and logs correctly.
  It says **nothing** about whether these places mean what section 4 says.
- After a full press om-emu's camera sends the stabiliser command 8 (mode), which fails there: om-emu has no stabiliser.
- **Status answers**: P1 keeps the first 8 of each kind after a half-press, then one in 64.
- **Limits:** 255 events for each CPU since power-on, and the clock starts again after 35 minutes. `tools/readlog.py` says when a log is
  not evidence. Switch the camera off and on between tests, and take the old ASTRO.TXT off the card: when a run writes nothing, the
  old file looks like its log. Before section 4 is loaded nothing is seen. Commands to the stabiliser with the id 255 go another way
  (0x6016d97d -> 0x6016f505) and are not logged; all numbered ones, stop and center included, are.

What P1 should settle on the camera (each with `readlog.py`'s output kept in the results):

1. Which shutter command a 1 s and a 30 s still use, and that start and end come once per light frame, never for the dark one.
2. What the stabiliser is told before, during and after an exposure, with IS on and off. **Above all: does the camera itself
   send stop, centering or end IS when an exposure ends?** That decides whether P2's independent stop can exist.
3. Whether the status answers hold a measured position or an echo.
4. The same for Bulb ended early, a Live Time refresh, the silent shutter, and noise reduction On.
5. Roll and pitch with the camera level, tilted up 30, 60 and 90 degrees, and on its side.
6. Multiple Exposure and Image Overlay: that `pair in` / `pair out` appear, and whether the first frame's buffer stays.

## 10. Builds and workspace

- **Reproducible:** the same base, source and id give the same package. Checksums of the packages tested here:

  | Build | Base | sha256 of E1479999.BIN |
  |---|---|---|
  | P0, `astro-p0-1` | stock 1.1 | `ac2a557e3cd067b9e4d92079781f8c058ee7d880e35d5e045e8de75456818047` |
  | P1, `astro-p1-1` | stock 1.1 | `ebc79e8a4ad591e9d447528a6a86bf9afd2cdf8a5c2d7d34e78f8e22eb7691d3` |
  | P0, `astro-p0-1` | Caduceus v0.42.1 | `d8d7d9666b266c989eb8deadb2b48759ff299e82a076a68540b31feb127a0e3b` |
  | P1, `astro-p1-1` | Caduceus v0.42.1 | `5e42974e9dea90a34922a38485b9bdc09d4f2ff97781af50ab01b51e791df59e` |
- Stock file: sha256 `8c133084414533159f587bf46bfb4152714c4074312a47c8d8503e33d605696d`. `firmware/patch.py --release v0.42.1`
  rebuilds the released package byte for byte (`b0252081...9c0e`).
- **On a Mac** `research/setup.sh` needs `brew install mtools fribidi` and
  `DYLD_FALLBACK_LIBRARY_PATH=/opt/homebrew/lib`. Its last step (the build check) still fails: the system's bash drops
  that variable. `firmware/build.py` run by hand works.

## 11. Decisions for Mason

1. **P2 and the independent stop.** The spec keeps P2 off the camera while a stale target can stay active. The controller
   shows no time limit of its own. Wait for P1's item 2 before you decide.
2. **Foreground blend.** Accept a straight, soft-edged horizon (Live GND's own merge), or plan on a matched pair of files
   that a computer blends?
