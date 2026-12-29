/* P0: is our code in the camera, and does the half-press reach it? It counts half-presses and, with ASTRO.CFG, logs the
 * shutter button. It sends no command to anything: no path to the stabiliser exists in this build.
 * docs/superpowers/specs/2026-12-02-astrotracer-phase1-design.md, "P0 and P1". */
 .include "alog.s"

/* at_half: `call at_half,[d2,d3,a2,a3],36`, build_astro.py's hook at 0x60415216 (HLS_EVENT task; the shutter waits).
 * a0 = the camera's event word. */
 .global at_half
at_half:
 call al_key,[d2,d3,a2,a3],36
 ret [d2,d3,a2,a3],36

at_kinds: AL_KEYS
