/* P0: is our code in the camera, and does the half-press reach it? It counts half-presses and, with ASTRO.CFG, logs each
 * half-press and release. It sends no command to anything: no path to the stabiliser exists in this build.
 * docs/superpowers/specs/2026-12-02-astrotracer-phase1-design.md, "P0 and P1". */
 .include "alog.s"

/* at_half: `call at_half,[d2,d3,a2,a3],36`, build_astro.py's hook at 0x60415216 (HLS_EVENT task; the shutter waits).
 * a0 = the camera's event word: byte 2 is 0 at a half-press and 1 at the release (0x02000100, 0x02010100 in om-emu;
 * upstream reads the same byte on the camera, lg_pr). The low half is 0x100 for both; the site also takes 0x101,
 * which om-emu never sent, so the whole word is logged. */
 .global at_half
at_half:
 mov (a0),d3
 movbu (2,a0),d2
 and 1,d2                         /* 0 half-press, 1 release: also the event kind */
 bne 1f
 mov (at_presses + UC),d0
 inc d0
 mov d0,(at_presses + UC)
1:
 mov 1,d0
 sub d2,d0
 movbu d0,(al_down + UC)
 call al_go,[d2,d3,a2,a3],32
 mov d2,d0
 mov d3,d1
 mov (at_presses + UC),a0
 call al_ev,[d2,d3,a2],24
 ret [d2,d3,a2,a3],36

at_kinds: .ascii "half    release "
 .balign 16
 .global at_presses
at_presses: .long 0
 .balign 16
