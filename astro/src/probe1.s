/* P1: what does the camera do, and when? It only listens. Each handler below runs where the camera calls one of its own
 * routines, notes what is there and lets the call go on. No handler calls the stabiliser's module: this build cannot
 * send a motion command (test_probe1.py checks every call that leaves our code).
 * docs/superpowers/specs/2026-12-02-astrotracer-phase1-design.md, "P0 and P1"; astro/NOTES.md for each place.
 *
 * All handlers: `call HANDLER,[d2,d3,a2,a3],36` from build_astro.py's glue, with the registers of the place itself and
 * its sp in a1. They may change any register. Only at_half, at_over and at_lover run in a task. Take the others for
 * interrupts: they only read memory and call al_ev. */
 .include "alog.s"
 .set K_HALF, 0                   /* event kinds: the order of at_kinds. Values: */
 .set K_RELEASE, 1                /* the camera's event word; half-presses so far */
 .set K_TILT, 2                   /* roll << 16 | pitch, 0.1 degree; orientation << 16 | pitch valid << 8 | roll valid */
 .set K_SHUTTER, 3                /* type << 16 | driver command (type 1: dark frame); its second word (time?) */
 .set K_CURTAIN, 4                /* event bits; type << 16 | request */
 .set K_MEASURED, 5               /* type << 16 | request; the time the driver measured */
 .set K_STEP, 6                   /* step; the capture's flags */
 .set K_SEND, 7                   /* stabiliser command id << 16; its first 4 argument bytes */
 .set K_REPLY, 8                  /* id << 16 | error; the first 4 bytes of the answer */
 .set K_MORE, 9                   /* the next 8 bytes of a status answer */
 .set K_OVER, 10                  /* 0 still, 1 Live, << 16 | TAKE_MAIN's state; stop flags << 16 | first error */
 .set K_PAIRIN, 11                /* the two raw buffers' ids */
 .set K_PAIROUT, 12               /* the result's id; width << 16 | height */
 .set K_GNDIN, 13                 /* Live GND's last step: its two inputs' addresses (weak, strong) */
 .set K_GNDOUT, 14                /* the output's address; A << 16 | width of the line */
 .global at_half, at_shut, at_curt, at_step, at_send, at_reply, at_over, at_lover, at_pair, at_gnd
 .set POLL_ALL, 8                 /* of each status question: the first answers after a half-press, then */
 .set POLL_EACH, 64               /* ... one in so many */

at_half:
 mov (a0),d3
 movbu (2,a0),d2
 and 1,d2                         /* 0 half-press, 1 release: also the event kind */
 bne 1f
 mov (at_presses + UC),d0
 inc d0
 mov d0,(at_presses + UC)
 call p1_zero,[],0
1:
 mov 1,d0
 sub d2,d0
 movbu d0,(al_down + UC)
 call al_go,[d2,d3,a2,a3],32
 mov d2,d0
 mov d3,d1
 mov (at_presses + UC),a0
 call al_ev,[d2,d3,a2],24
 cmp 0,d2
 bne 2f
 call p1_tilt,[d2,d3,a2,a3],36
2:
 ret [d2,d3,a2,a3],36

/* d1 = driver command, a2 = its record: +0 command, +2 type. 18, 19, 24: the exposure is timed from here; 22: Live opens
 * the curtain. */
at_shut:
 exthu d1
 mov d1,d0
 add -17,d0
 cmp 8,d0
 bhi 9f                           /* not a shutter command (17 to 25) */
 mov 1,d3
 cmp 18,d1
 beq 1f
 cmp 19,d1
 beq 1f
 cmp 24,d1
 beq 1f
 cmp 22,d1
 bne 2f
1:
 movbu d3,(al_busy + UC)
2:
 movbu (2,a2),d0
 asl 16,d0
 or d0,d1
 mov (4,a2),a0
 mov K_SHUTTER,d0
 call al_ev,[d2,d3,a2],24
9:
 ret [d2,d3,a2,a3],36

/* d0 = event bits, a2 = the request: +0 command, +2 type, +16 the measured time. 0x20000: the time is up. 0x40000: the
 * second curtain has finished. 0x80000 alone is only progress. */
at_curt:
 mov d0,d3
 and 0x170000,d0
 beq 9f
 movhu (a2),d2
 movbu (2,a2),d0
 asl 16,d0
 or d0,d2
 mov K_CURTAIN,d0
 mov d3,d1
 mov d2,a0
 call al_ev,[d2,d3,a2],24
 and 0x40000,d3
 beq 9f
 mov K_MEASURED,d0
 mov d2,d1
 mov (16,a2),a0
 call al_ev,[d2,d3,a2],24
 clr d0
 movbu d0,(al_busy + UC)
9:
 ret [d2,d3,a2,a3],36

/* d1 = step, (20,a1) = its object, whose first word is the capture: +140 its flags. 2: silent, which never comes to
 * at_shut, and whose first and last exposed frames are steps 0x10100000 and 0x11000000. */
at_step:
 mov d1,d3
 clr d2
 mov (20,a1),a0
 cmp 0,a0
 beq 1f
 mov (a0),a0
 cmp 0,a0
 beq 1f
 mov (140,a0),d2
1:
 btst 2,d2
 beq 3f
 mov 1,d0
 cmp 0x10100000,d3
 beq 2f
 clr d0
 cmp 0x11000000,d3
 bne 3f
2:
 movbu d0,(al_busy + UC)
3:
 mov K_STEP,d0
 mov d3,d1
 mov d2,a0
 call al_ev,[d2,d3,a2],24
 ret [d2,d3,a2,a3],36

/* a0 = the transaction, +28 the packet: +12 the command's id, +16 its arguments. The status questions (17 to 25) are
 * left out: their answers say it. */
at_send:
 mov (28,a0),a2
 movhu (12,a2),d1
 and 255,d1
 mov d1,d0
 add -17,d0
 cmp 8,d0
 bls 9f
 asl 16,d1
 mov (16,a2),a0
 mov K_SEND,d0
 call al_ev,[d2,d3,a2],24
9:
 ret [d2,d3,a2,a3],36

/* d2 = the error, a3 = the packet, with the answer from +16. */
at_reply:
 movhu (12,a3),d3
 and 255,d3
 mov d3,d0
 add -17,d0
 cmp 8,d0
 bhi 1f
 mov d3,d1                        /* a status question: not every answer */
 asl2 d1
 mov p1_polls + UC - 4 * 17,a0
 add d1,a0
 mov (a0),d0
 mov d0,d1
 inc d1
 mov d1,(a0)
 cmp POLL_ALL,d0
 bcs 1f
 and POLL_EACH - 1,d0
 bne 9f
1:
 mov d3,d1
 asl 16,d1
 exthu d2
 or d2,d1
 mov (16,a3),a0
 mov K_REPLY,d0
 call al_ev,[d2,d3,a2],24
 add -17,d3
 cmp 8,d3
 bhi 9f
 mov (20,a3),d1
 mov (24,a3),a0
 mov K_MORE,d0
 call al_ev,[d2,d3,a2],24
9:
 ret [d2,d3,a2,a3],36

/* TAKE_MAIN's own message "the exposure is over". */
at_over:
 clr d2
 bra p1_end
at_lover:
 mov 1,d2
p1_end:
 asl 16,d2
 movhu (TK_STATE),d0
 or d0,d2
 movhu (TK_FLAGS),d3
 asl 16,d3
 movhu (TK_ERROR),d0
 or d0,d3
 mov K_OVER,d0
 mov d2,d1
 mov d3,a0
 call al_ev,[d2,d3,a2],24
 call p1_tilt,[d2,d3,a2,a3],36
 ret [d2,d3,a2,a3],36

/* Multiple Exposure and Image Overlay: a0 = the parameters (+18 width, +22 height), a2 = the request (+12, +16 the two
 * raw buffers, +20 the result). */
at_pair:
 movhu (18,a0),d3
 asl 16,d3
 movhu (22,a0),d0
 or d0,d3
 mov (12,a2),d1
 mov (16,a2),a0
 mov K_PAIRIN,d0
 call al_ev,[d2,d3,a2],24
 mov (20,a2),d1
 mov d3,a0
 mov K_PAIROUT,d0
 call al_ev,[d2,d3,a2],24
 ret [d2,d3,a2,a3],36

/* Live GND's last step: a0 = the parameters: +8, +12 the two raw frames, +16 the result, +20 the line. */
at_gnd:
 mov a0,a3
 mov (8,a3),d1
 mov (12,a3),a0
 mov K_GNDIN,d0
 call al_ev,[d2,d3,a2],24
 mov (16,a3),d1
 mov (20,a3),a0
 mov K_GNDOUT,d0
 call al_ev,[d2,d3,a2],24
 ret [d2,d3,a2,a3],36

/* p1_tilt: `call p1_tilt,[d2,d3,a2,a3],36`, from a task: the level gauge's angles now. (4,sp) the camera's record: +2
 * roll, +4 valid, +6 pitch, +8 valid, +10 orientation. */
p1_tilt:
 movbu (al_on + UC),d0
 cmp 1,d0
 bne 9f
 clr d0
 mov d0,(4,sp)
 mov d0,(8,sp)
 mov d0,(12,sp)
 mov sp,a0
 add 4,a0
 call LV_GET,[d2,d3,a2,a3],20
 movhu (6,sp),d1
 asl 16,d1
 movhu (10,sp),d0
 or d0,d1
 movbu (14,sp),d2
 asl 16,d2
 movbu (12,sp),d0
 asl 8,d0
 or d0,d2
 movbu (8,sp),d0
 or d0,d2
 mov d2,a0
 mov K_TILT,d0
 call al_ev,[d2,d3,a2],24
9:
 ret [d2,d3,a2,a3],36

/* p1_zero: `call p1_zero,[],0`: count the status answers from 0 again. Uses d0, d1, a0. */
p1_zero:
 mov p1_polls + UC,a0
 clr d0
 mov 9,d1
1:
 mov d0,(a0)
 inc4 a0
 add -1,d1
 bne 1b
 ret [],0

at_kinds:
 .ascii "half    release tilt    shutter curtain measuredstep    is send is replyis more over    "
 .ascii "pair in pair outgnd in  gnd out "
 .balign 16
 .global at_presses
at_presses: .long 0
p1_polls:   .space 9 * 4          /* answers to the status questions 17 to 25 since the last half-press */
 .balign 16
