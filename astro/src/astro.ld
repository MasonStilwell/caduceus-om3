/* The tracker's place in memory: section 4's gap, 0x60ab8000..0x60ac8000. build_astro.py checks the same numbers. */
SECTIONS {
  .astro 0x60ab8000 : {
    at_start = .;
    *(.astro.enter)
    *(.astro)
    . = ALIGN(4);
    at_end = .;
  }
  /DISCARD/ : { *(.comment) *(.note*) }
}
ASSERT(at_end <= 0x60ac8000, "the tracker's code is too large")
/* Stock 1.1 routines we call, by the names upstream uses (firmware/src/editor.ld). A call to an address given with
 * .set assembles wrong, so they are here. Each is described in astro/NOTES.md. */
fopen           = 0x608d4d22;
fread           = 0x608d4eb7;
fwrite          = 0x608d4da9;
fclose          = 0x608d4d2b;
malloc          = 0x60024068;
LOCK            = 0x60075f73;
UNLOCK          = 0x60075fbc;
sdl_heap_alloc  = 0x60dd92e0;
sdl_heap_tag    = 0x60de941d;
sdl_task_create = 0x6004da3f;
sdl_task_start  = 0x60030899;
sdl_dly_tsk     = 0x60031581;
LV_GET          = 0x6007d59f;    /* the level gauge's angles, `[d2,d3,a2,a3],20`, a0 = a 12-byte record */
/* stock 1.1 data */
TK_STATE        = 0x62a67cf0;    /* TAKE_MAIN's state (14 still, 16 Live, 17 Live Composite) */
TK_FLAGS        = 0x62a75094;    /* the shot: 1 stop, 2 abort or error */
TK_ERROR        = 0x62a74b6c;    /* the shot's first error */
MS_A            = 0x603692f8;    /* the media's mount words: 0xf000 = mounted */
MS_B            = 0x60369300;
MS_C            = 0x60369308;
