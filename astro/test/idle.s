/* A probe that does nothing: the smallest thing build_astro.py can place. For test_build_astro.py only. */
 .section .astro,"ax"
 .global at_half
at_half:                          /* `call at_half,[d2,d3,a2,a3],36` at each half-press / release event */
 ret [d2,d3,a2,a3],36
