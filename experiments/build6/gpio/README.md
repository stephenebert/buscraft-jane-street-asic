# GPIO replay at a coincident clock edge

When replaying a GPIO guest schedule, compile this [testbench](tb.v) in place
of the general Linux integration wrapper. Pass
`-DASIC_TOP=tt_um_stephen_ebert_flex6`. Use the same wrapper for RTL and gates.

The archived 40 MHz schedule with a 12.5 ns phase changes the I²C inputs
at a clock edge. In the original zero-delay simulation the ordering of the
input and clock updates depended on the model. The pulse on gates began
and ended one cycle (25 ns) later. Linux still received both notifications.

This fixture makes the ordering explicit. It lets the inputs settle, then
delivers the clock through a nonblocking assignment at the same simulation
time. The guest requests, bus transition timestamps and core period stay
fixed. The original Linux fixture is retained for comparison.

| Stimulus | RTL and gate observations with ordered clock |
| --- | --- |
| 2 ps early | Both use the earlier cycle |
| Coincident | Both match the archived 6,484 rows |
| 2 ps late | Both use the following cycle |

The pulse remained 1.500 ms wide in each case. The original 53-run gate
comparison still has 52 exact matches. The corrected run is a focused
replay of the exception and controls. The same fixture reproduced the
identical 6,484 rows on the earlier Build 5 gates, including all 1,019
requests and both notifications. This ordering convention says
nothing about metastability or setup and hold behavior on silicon.
