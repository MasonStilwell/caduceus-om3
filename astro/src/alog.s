/* The probes' small card log: OM3MOD/ASTRO.TXT. Included by each probe source. astro/tools/readlog.py reads the file.
 *
 * On only when OM3MOD/ASTRO.CFG holds this build's id and "log=on" (al_go). Events go to lists in memory (al_ev); a
 * task of ours writes the file when things are quiet (at_writer). So the camera's own tasks do no card work for us,
 * except one look for ASTRO.CFG, at the first shutter event of a power-on. Upstream's debug log works the same way on
 * the camera (firmware/src/debuglog.s).
 *
 * The main program runs on several CPUs, whose caches do not follow each other. So each CPU has its own list, LOCK
 * (no interrupts and no task switch on this CPU) is enough to add to it, and everything of ours that changes is read
 * and written through its uncached address (+ UC; malloc's memory is uncached already). No CPU waits for another here.
 *
 * The file has a fixed length, with spaces: the camera's fopen "w" does not truncate. Nothing overwrites an event: when
 * a list is full the rest are only counted ("lost"), and a run with lost events proves nothing.
 *
 * The probe defines at_kinds: 8 characters for each event kind (padded with spaces). The first four are AL_KEYS.
 */
 .section .astro,"ax"
 .set UC, 0x40000000              /* cached address + UC = the same memory, uncached */
 .set CPU_ID, 0x8050              /* this CPU's number, 0 to 3 */
 .set USCLK, 0x98900284           /* microseconds, counting down from 0x7fffffff; one clock for all CPUs */
 .set AL_CPUS, 4
 .set AL_N, 255                   /* events kept for each CPU: 16 bytes each, after 16 bytes with the two counts */
 .set AL_MEM, AL_CPUS * 4096      /* malloc gives at most 16448 */
 .set AL_HEAD, 512                /* the file: its start, then one part for each CPU */
 .set AL_PART, 12288              /* 255 lines of 45, a title and the end line */
 .set AL_POLL, 100                /* the writer looks every 100 ms */
 .set AL_QUIET, 10                /* ... and writes after this many looks with nothing new */
 .set AL_LONGEST, 100             /* ... or this many (10 s) with something not written yet: events that never stop */
 .set AL_BUSYMAX, 6000            /* ... and in this many (10 min) even when al_busy was left set */
 .set AL_TRIES, 5                 /* failed writes before it waits for the next event */
 .set AL_STACK, 4096
 .set AL_PRIO, 56                 /* as upstream's log writer, camera-tested */

/* al_key: `call al_key,[d2,d3,a2,a3],36`, a0 = the camera's event word at 0x60415216 (HLS_EVENT task) -> d0 1 at a
 * half-press, else 0. Counts half-presses, keeps al_down, switches the log on at the first event and logs each one:
 * event kinds 0 half-press, 1 its release, 2 full press, 3 its release; values: the word, half-presses so far.
 * The word: low half 0x100 half-press, 0x101 full press. Byte 2: 0 pressed, 1 released, seen in om-emu; upstream reads it
 * on the camera (lg_pr). The camera knows two more pairs, 4 and 5, 7 and 8 (its table at 0x60624d1c; what presses them is
 * not known), and turns the last into 0 and 1 itself, after us. */
 .set AL_UPS, 1 << 1 | 1 << 5 | 1 << 8
 .macro AL_KEYS
 .ascii "half    release full    full up "
 .endm
al_key:
 mov (a0),d3
 movbu (2,a0),d1
 and 15,d1
 mov AL_UPS,d2
 lsr d1,d2
 and 1,d2                         /* 1 = released */
 btst 1,d3
 bne 2f                           /* a full press comes between a half-press and its release */
 mov 1,d0
 sub d2,d0
 movbu d0,(al_down + UC)
 mov (at_presses + UC),d1
 add d0,d1
 mov d1,(at_presses + UC)
 bra 3f
2:
 add 2,d2
3:
 call al_go,[d2,d3,a2,a3],32
 mov d2,d0
 mov d3,d1
 mov (at_presses + UC),a0
 call al_ev,[d2,d3,a2],24
 clr d0
 cmp 0,d2
 bne 4f
 mov 1,d0
4:
 ret [d2,d3,a2,a3],36

/* al_go: `call al_go,[d2,d3,a2,a3],32`, at a shutter event in the HLS_EVENT task. Decides once, when a card is in,
 * whether the log is on, and then makes the writer task. No card: it asks again at the next event. */
al_go:
 movbu (al_on + UC),d0
 cmp 0,d0
 bne 9f
 call al_med,[],0
 cmp 0,d0
 beq 9f
 call al_cfg,[d2,d3,a2,a3],28
 mov d0,d2
 cmp 1,d2
 bne 8f
 mov AL_PART,d0
 call malloc,[],4
 cmp 0,a0
 beq 7f
 mov a0,(al_buf + UC)
 mov AL_MEM,d0
 call malloc,[],4
 cmp 0,a0
 beq 7f
 mov a0,(al_mem + UC)
 clr d0                           /* each CPU's counts: events, lost */
 mov AL_CPUS,d1
1:
 mov d0,(a0)
 mov d0,(4,a0)
 add 4096,a0
 add -1,d1
 bne 1b
 mov AL_STACK,d0
 mov sdl_heap_tag,a0
 mov 260,d1
 call sdl_heap_alloc,[],4
 cmp 0,a0
 beq 7f
 mov AL_PRIO,d0
 mov d0,(4,sp)
 mov AL_STACK,d0
 mov d0,(8,sp)
 mov a0,(12,sp)
 mov al_tname,a0
 clr d0
 mov d0,d1
 mov at_writer,a1
 call sdl_task_create,[d2,d3,a2,a3],56
 cmp 0,d0
 ble 7f
 exth d0
 mov 1,d1
 movbu d1,(al_on + UC)
 call sdl_task_start,[d2,d3,a2],16
 cmp 0,d0
 bge 9f
7:
 mov 2,d2                         /* no memory or no task: no log */
8:
 movbu d2,(al_on + UC)
9:
 ret [d2,d3,a2,a3],32

/* al_cfg: `call al_cfg,[d2,d3,a2,a3],28` -> d0 1 when OM3MOD/ASTRO.CFG is exactly: this build's id, a line end,
 * "log=on", and then a line end or nothing. Anything else: 2. */
al_cfg:
 mov al_pcfg,a0
 mov al_mr,a1
 call fopen,[],4
 cmp 0,a0
 beq 8f
 mov a0,a2
 mov al_rb + UC,a0
 mov 1,d0
 mov 64,d1
 mov a2,a1
 call fread,[d2,d3,a2,a3],24
 mov d0,d2
 mov a2,a0
 call fclose,[d2,a2,a3],16
 cmp 0,d2
 ble 8f
 cmp 64,d2
 bgt 8f
 mov al_rb + UC,a0
 mov a0,a1
 add d2,a1
 clr d0
 movbu d0,(a1)                    /* al_rb has room for the 0 */
 mov at_id,a1
 call al_pre,[],0
 cmp 0,d0
 beq 8f
 movbu (a0),d0                    /* the id must end here */
 cmp 13,d0
 bne 1f
 inc a0
 movbu (a0),d0
1:
 cmp 10,d0
 bne 8f
 inc a0
 mov al_ask,a1
 call al_pre,[],0
 cmp 0,d0
 beq 8f
 movbu (a0),d1
 mov 1,d0
 cmp 0,d1
 beq 9f
 cmp 13,d1
 beq 9f
 cmp 10,d1
 beq 9f
8:
 mov 2,d0
9:
 ret [d2,d3,a2,a3],28

/* al_pre: `call al_pre,[],0`, a0 text, a1 the string it must start with -> d0 1 and a0 after it, or d0 0. Uses d1. */
al_pre:
 movbu (a1),d1
 cmp 0,d1
 beq 2f
 movbu (a0),d0
 cmp d0,d1
 bne 3f
 inc a0
 inc a1
 bra al_pre
2:
 mov 1,d0
 ret [],0
3:
 clr d0
 ret [],0

/* al_med: `call al_med,[],0` -> d0 1 when a card is mounted (the camera's medium words, as upstream's lg_med). Uses d1. */
al_med:
 mov 61440,d1
 mov (MS_A),d0
 cmp d1,d0
 beq 1f
 mov (MS_B),d0
 cmp d1,d0
 beq 1f
 mov (MS_C),d0
 cmp d1,d0
 beq 1f
 clr d0
 ret [],0
1:
 mov 1,d0
 ret [],0

/* al_ev: `call al_ev,[d2,d3,a2],24`, d0 = event kind, d1 and a0 = two values -> one event in this CPU's list. Does
 * nothing with the log off. From any task or interrupt: LOCK (stock) is made for both. Touches no card. Uses d0, d1,
 * a0, a1. */
al_ev:
 mov d0,d2
 mov d1,d3
 mov a0,a2
 movbu (al_on + UC),d0
 cmp 1,d0
 bne 9f
 clr d0
 call LOCK,[d2],8
 mov d0,(4,sp)                    /* LOCK's token */
 mov (CPU_ID),d1
 and AL_CPUS - 1,d1
 asl 12,d1
 mov (al_mem + UC),a0
 add d1,a0                        /* this CPU's list */
 mov (a0),d1
 cmp AL_N,d1
 bcs 1f
 mov (4,a0),d1
 inc d1
 mov d1,(4,a0)
 bra 2f
1:
 mov d1,d0
 asl 4,d0
 mov a0,a1
 add d0,a1
 mov d2,(16,a1)
 mov (USCLK),d0
 mov d0,(20,a1)
 mov d3,(24,a1)
 mov a2,(28,a1)
 inc d1
 mov d1,(a0)                      /* last: the writer sees only finished events */
2:
 mov (4,sp),d0
 call UNLOCK,[d2],8
9:
 ret [d2,d3,a2],24

/* al_sum: `call al_sum,[],0` -> d0 = the events kept so far, and 1 more for each list that lost some. So a full list is
 * written once more and then no longer. Uses d1, a0, a1. */
al_sum:
 mov (al_mem + UC),a0
 clr d0
 mov AL_CPUS,a1
1:
 mov (a0),d1
 add d1,d0
 mov (4,a0),d1
 cmp 0,d1
 beq 2f
 inc d0
2:
 add 4096,a0
 add -1,a1
 cmp 0,a1
 bne 1b
 ret [],0

/* at_writer: our task's entry (ASTROLOG). Writes the file when there is something new, nothing came for a second (or it
 * waits for 10), the shutter button is up, al_busy is 0 and a card is in. It never ends; switching off ends it.
 * d3: events seen, a3: looks since the last one, a2: looks with something not written, (4,sp) the file. */
 .global at_writer
at_writer:
 add -16,sp                       /* (0,sp) is the calls' */
 clr d3
0:
 mov 0,a2
 mov 0,a3
1:
 mov AL_POLL,d0
 call sdl_dly_tsk,[d2,a2,a3],16
 call al_sum,[],0
 mov (al_done + UC),d1
 cmp d1,d0
 beq 0b
 inc a2
 inc a3
 cmp d3,d0
 beq 2f
 mov d0,d3
 clr d1
 mov d1,(al_bad + UC)
 mov 0,a3
2:
 movbu (al_down + UC),d0
 cmp 0,d0
 bne 1b
 movbu (al_busy + UC),d0
 cmp 0,d0
 beq 3f
 cmp AL_BUSYMAX,a2
 bcs 1b
3:
 cmp AL_QUIET,a3
 bcc 4f
 cmp AL_LONGEST,a2
 bcs 1b
4:
 call al_med,[],0
 cmp 0,d0
 beq 1b
 mov (al_writes + UC),d0
 inc d0
 mov d0,(al_writes + UC)
 mov (USCLK),d0
 mov d0,(al_stamp + UC)
 mov al_ptxt,a0
 mov al_mw,a1
 call fopen,[],4
 cmp 0,a0
 beq 6f
 mov a0,(4,sp)
 clr d2                           /* parts written */
4:
 mov d2,d0
 call al_text,[d2,d3,a2,a3],32
 mov (4,sp),a1
 mov (al_buf + UC),a0
 mov 1,d1
 call fwrite,[d2,d3,a2,a3],24
 cmp 1,d0
 bne 5f
 inc d2
 cmp AL_CPUS + 1,d2
 bcs 4b
5:
 mov (4,sp),a0
 call fclose,[d2,a2,a3],16
 cmp AL_CPUS + 1,d2
 bne 6f
 mov d3,(al_done + UC)
 bra 1b
6:                                /* it did not work: wait again, and give up after AL_TRIES until the next event */
 mov (al_bad + UC),d0
 inc d0
 mov d0,(al_bad + UC)
 cmp AL_TRIES,d0
 blt 0b
 mov d3,(al_done + UC)
 bra 0b

/* al_text: `call al_text,[d2,d3,a2,a3],32`: part d0 of the file in al_buf (0 its start, 1 to 4 a CPU's list) -> d0 its
 * length. d2 the part, then the row; (4,sp) the rows; (8,sp) the length; (12,sp) the part. */
al_text:
 mov d0,(12,sp)
 mov AL_HEAD,d1
 cmp 0,d0
 beq 1f
 mov AL_PART,d1
1:
 mov d1,(8,sp)
 mov (al_buf + UC),a0
 lsr 2,d1
 mov 0x20202020,d0
2:
 mov d0,(a0)
 inc4 a0
 add -1,d1
 bne 2b
 mov (al_buf + UC),a0
 mov (12,sp),d2
 cmp 0,d2
 bne al_list
 mov al_t1,a1
 call al_s,[],0
 mov at_id,a1
 call al_s,[],0
 mov al_t2,a1
 call al_s,[],0
 mov at_base,a1
 call al_s,[],0
 mov al_t3,a1
 call al_s,[],0
 mov (at_presses + UC),d0
 mov 5,d1
 call al_d,[d2,d3,a2],16
 mov al_t4,a1
 call al_s,[],0
 mov (al_writes + UC),d0
 mov 4,d1
 call al_d,[d2,d3,a2],16
 call al_mark,[d2],8
 mov al_t5,a1
 call al_s,[],0
 jmp al_tret
al_list:
 add -1,d2
 mov al_t6,a1
 call al_s,[],0
 mov d2,d0
 mov 1,d1
 call al_d,[d2,d3,a2],16
 mov al_t7,a1
 call al_s,[],0
 asl 12,d2
 mov (al_mem + UC),a3
 add d2,a3                        /* the CPU's list */
 mov (a3),d0
 mov d0,(4,sp)
 mov 4,d1
 call al_d,[d2,d3,a2],16
 mov al_t8,a1
 call al_s,[],0
 mov (4,a3),d0
 mov 5,d1
 call al_d,[d2,d3,a2],16
 call al_mark,[d2],8
 mov al_nl,a1
 call al_s,[],0
 add 16,a3
 clr d2
3:
 mov (4,sp),d0
 cmp d0,d2
 bcc 5f
 inc d2
 mov d2,d0
 mov 3,d1
 call al_d,[d2,d3,a2],16
 inc a0                           /* the buffer is spaces already */
 mov (4,a3),d1
 mov 0x7fffffff,d0
 sub d1,d0
 mov 10,d1
 call al_d,[d2,d3,a2],16
 inc a0
 mov (a3),d0
 asl 3,d0
 mov at_kinds,a1
 add d0,a1
 mov 8,d1
4:
 movbu (a1),d0
 movbu d0,(a0)
 inc a0
 inc a1
 add -1,d1
 bne 4b
 inc a0
 mov (8,a3),d0
 call al_x,[d2],8
 inc a0
 mov (12,a3),d0
 call al_x,[d2],8
 mov al_nl,a1
 call al_s,[],0
 add 16,a3
 bra 3b
5:
 mov (12,sp),d0
 cmp AL_CPUS,d0
 bne al_tret
 mov al_t9,a1
 call al_s,[],0
 call al_mark,[d2],8
 mov al_nl,a1
 call al_s,[],0
al_tret:
 mov (8,sp),d0
 ret [d2,d3,a2,a3],32

/* al_mark: `call al_mark,[d2],8`: this write's mark at a0 -> a0 after it. The same in every part, and another at the next
 * write or power-on, so a file with old parts in it shows. Uses d0, d1, a1. */
al_mark:
 mov al_ts,a1
 call al_s,[],0
 mov (al_stamp + UC),d0
 call al_x,[d2],8
 ret [d2],8

/* al_s: `call al_s,[],0`: the string at a1 to a0 -> a0 after it. Uses d0, a1. */
al_s:
 movbu (a1),d0
 cmp 0,d0
 beq 1f
 movbu d0,(a0)
 inc a0
 inc a1
 bra al_s
1:
 ret [],0

/* al_d: `call al_d,[d2,d3,a2],16`: d0 (unsigned) in decimal, right-aligned in d1 places over spaces at a0 -> a0 after
 * them. Digits that do not fit are left out. Uses d0, d1, a1, MDR. */
al_d:
 mov a0,a2
 add d1,a2                        /* the end */
 mov a0,d3
 mov a2,a1
 mov 10,d2
1:
 clr d1
 mov d1,mdr
 divu d2,d0
 mov mdr,d1
 add 48,d1
 add -1,a1
 movbu d1,(a1)
 cmp 0,d0
 beq 2f
 cmp d3,a1
 bne 1b
2:
 mov a2,a0
 ret [d2,d3,a2],16

/* al_x: `call al_x,[d2],8`: d0 as 8 hex digits at a0 -> a0 after them. Uses d0, d1, a1. */
al_x:
 mov d0,d2
 mov 28,d1
1:
 mov d2,d0
 lsr d1,d0
 and 15,d0
 mov al_hex,a1
 movbu (d0,a1),d0
 movbu d0,(a0)
 inc a0
 add -4,d1
 bge 1b
 ret [d2],8

al_pcfg:  .asciz "C:\\OM3MOD\\ASTRO.CFG"
al_ptxt:  .asciz "C:\\OM3MOD\\ASTRO.TXT"
al_mr:    .asciz "r"
al_mw:    .asciz "w"
al_tname: .asciz "ASTROLOG"
al_ask:   .asciz "log=on"
al_hex:   .ascii "0123456789abcdef"
al_t1:    .asciz "OM-3 astro probe log, format 2\r\nbuild="
al_t2:    .asciz "\r\nbase="
al_t3:    .asciz "\r\npresses="
al_t4:    .asciz " writes="
al_t5:    .asciz "\r\nn, microseconds since power-on (starts again after 35 min), event, two values in hex\r\n"
al_t6:    .asciz "cpu "
al_t7:    .asciz " events="
al_t8:    .asciz " lost="
al_t9:    .asciz "END"
al_ts:    .asciz " stamp="
al_nl:    .asciz "\r\n"
 .balign 16                       /* from here on: what changes, uncached only */
 .global al_mem, al_down, al_busy, at_presses
al_mem:    .long 0                /* the four lists (malloc): 4096 bytes each: events, lost, 0, 0, then per event kind,
                                     USCLK, two values */
al_buf:    .long 0                /* the writer's text (malloc) */
al_done:   .long 0                /* events in the last file written */
al_writes: .long 0
al_stamp:  .long 0                /* the clock when the last write began */
al_bad:    .long 0                /* failed writes since the last event */
at_presses: .long 0               /* half-presses since power-on */
al_on:     .byte 0                /* 0 not decided, 1 on, 2 off */
al_down:   .byte 0                /* 1 while the shutter button is held */
al_busy:   .byte 0                /* the probe: 1 while the camera must not be disturbed */
 .balign 4
al_rb:     .space 68              /* ASTRO.CFG */
 .balign 16
