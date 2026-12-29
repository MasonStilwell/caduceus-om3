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
